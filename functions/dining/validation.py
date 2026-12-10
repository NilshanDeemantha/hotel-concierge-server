"""Server-side validation of dining orders and meal serving schedules against `menuItems`."""

import re
from datetime import date, datetime, timedelta

from core.config import HOTEL_TIMEZONE
from core.errors import DiningError
from dining.constants import (
    CHANGE_WINDOW_BUFFER_MINUTES,
    COURSES,
    DEFAULT_PREP_MINUTES_BY_COURSE,
    DEFAULT_PREP_MINUTES_BY_MEAL,
    FUZZY_MIN_GAP,
    FUZZY_MIN_RATIO,
    MAX_ITEMS,
    MAX_NOTE_CHARS,
    MEAL_HOURS,
    MEAL_SERVING_WINDOWS,
    MEALS,
)
from repositories import bookings_repo, menu_repo
from utils.datetime_utils import format_hotel_clock, format_hotel_clock_and_date, parse_iso_date
from utils.text_utils import clean_single_line, fuzzy_find, normalize_key

_ASAP_TOKENS = frozenset({"asap", "now", "right now", "as soon as possible", "immediately"})
_TIME_RE = re.compile(
    r"^(?:(?P<date>\d{4}-\d{2}-\d{2}|today|tomorrow)(?:[T\s]+(?:at\s+)?)?)?"
    r"(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<ampm>am|pm|a\.m\.|p\.m\.)?$",
    re.I,
)


def _match_dish(want: str, pool: list[tuple[str, dict]]) -> tuple[tuple[str, dict] | None, list[str]]:
    def find(name: str) -> tuple[tuple[str, dict] | None, list[str]]:
        return fuzzy_find(
            name,
            pool,
            get_id=lambda pair: pair[0],
            get_name=lambda pair: pair[1].get("name", ""),
            min_ratio=FUZZY_MIN_RATIO,
            min_gap=FUZZY_MIN_GAP,
        )

    matched, ambiguous = find(want)
    # Gemini sometimes adds the meal to a dish name: "Full English Breakfast" for "Full English".
    bare = " ".join(word for word in normalize_key(want).split() if word not in MEALS)
    if not matched and not ambiguous and bare and bare != normalize_key(want):
        return find(bare)
    return matched, ambiguous


def dish_prep_minutes(dish: dict, meal: str) -> int:
    """Returns a positive prep time in minutes for a dish, falling back cleanly by course or meal."""
    raw = dish.get("prepMinutes")
    if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0:
        return raw
    course = dish.get("course", "")
    if course in DEFAULT_PREP_MINUTES_BY_COURSE:
        return DEFAULT_PREP_MINUTES_BY_COURSE[course]
    return DEFAULT_PREP_MINUTES_BY_MEAL.get(meal, 30)


def validate_order(db, meal: str, dishes: list, special_requests: list | None = None) -> dict:
    """Validates a single-meal dining order (menu membership, availability, at most one dish per course, prep time)."""
    normalized_meal = normalize_key(meal or "")
    if normalized_meal not in MEALS:
        raise DiningError("Please tell me which meal this is for: breakfast, lunch or dinner.")

    dish_list = list(dishes or [])
    notes = list(special_requests or [])
    if notes and len(notes) != len(dish_list):
        raise DiningError(
            "Please give one special request for each dish, in the same order as the dishes, "
            "and leave it empty for a dish with none."
        )

    asked = [
        (str(dish).strip(), clean_single_line(notes[idx], MAX_NOTE_CHARS) if notes else "")
        for idx, dish in enumerate(dish_list[:MAX_ITEMS])
        if isinstance(dish, (str, int)) and str(dish).strip()
    ]
    if not asked:
        raise DiningError("Tell me which dishes you would like.")

    menu_items = menu_repo.list_menu_items(db)
    same_meal_pool = [(item_id, item) for item_id, item in menu_items if item.get("meal") == normalized_meal]
    other_meal_pool = [
        (item_id, item) for item_id, item in menu_items if item.get("meal") in MEALS and item.get("meal") != normalized_meal
    ]

    chosen: list[dict] = []
    for want, note in asked:
        matched, ambiguous = _match_dish(want, same_meal_pool)
        if ambiguous:
            raise DiningError(f'I am not sure which dish you mean by "{want}": {ambiguous[0]} or {ambiguous[1]}?')
        if not matched:
            elsewhere, _ = _match_dish(want, other_meal_pool)
            if elsewhere:
                other_meal = elsewhere[1]["meal"]
                raise DiningError(
                    f"{elsewhere[1]['name']} is on the {other_meal} menu, not the {normalized_meal} menu, and "
                    f"{other_meal} is served {MEAL_HOURS[other_meal]['served']}. An order is for one meal only: "
                    f"check it as a {other_meal} order."
                )
            raise DiningError(f'I could not find "{want}" on the {normalized_meal} menu. Please choose a dish from the menu.')

        dish_id, dish = matched
        if dish.get("available") is not True:
            raise DiningError(f"{dish['name']} is not available right now. Would you like to choose something else?")

        existing = next((item for item in chosen if item["id"] == dish_id), None)
        if existing:
            existing["specialRequest"] = existing["specialRequest"] or note
            continue

        chosen.append({
            "id": dish_id,
            "name": dish["name"],
            "course": dish.get("course", ""),
            "priceLKR": dish["priceLKR"],
            "prepMinutes": dish_prep_minutes(dish, normalized_meal),
            "specialRequest": note,
        })

    course_order = list(COURSES)
    for course, label in COURSES.items():
        duplicates = [item["name"] for item in chosen if item["course"] == course]
        if len(duplicates) > 1:
            raise DiningError(
                f"An order is one person's meal, so it can have only one {label}, but it has {' and '.join(duplicates)}. "
                "If they are for different people, check one order per person; otherwise ask which one they would like."
            )

    chosen.sort(key=lambda item: course_order.index(item["course"]) if item["course"] in COURSES else len(COURSES))
    prep_minutes = max(item["prepMinutes"] for item in chosen)
    return {
        "meal": normalized_meal,
        "items": chosen,
        "totalLKR": sum(item["priceLKR"] for item in chosen),
        "prepMinutes": prep_minutes,
        "changeWindowMinutes": CHANGE_WINDOW_BUFFER_MINUTES,
    }


def _round_up_minute(when: datetime) -> datetime:
    if when.second or when.microsecond:
        return when.replace(second=0, microsecond=0) + timedelta(minutes=1)
    return when.replace(second=0, microsecond=0)


def _window_bounds(target_day: date, meal: str) -> tuple[datetime, datetime]:
    start_hhmm, end_hhmm = MEAL_SERVING_WINDOWS[meal]
    sh, sm = (int(part) for part in start_hhmm.split(":"))
    eh, em = (int(part) for part in end_hhmm.split(":"))
    return (
        datetime(target_day.year, target_day.month, target_day.day, sh, sm, tzinfo=HOTEL_TIMEZONE),
        datetime(target_day.year, target_day.month, target_day.day, eh, em, tzinfo=HOTEL_TIMEZONE),
    )


def _parse_clock(raw: str) -> tuple[str | None, int, int]:
    cleaned = re.sub(r"^(?:at|for)\s+", "", (raw or "").strip(), flags=re.I)
    match = _TIME_RE.fullmatch(cleaned)
    if not match:
        raise DiningError(
            "Please tell me what time you would like your meal to be served (for example 7:30 pm or 19:30)."
        )
    hour = int(match.group("hour"))
    minute = int(match.group("minute") or 0)
    ampm = (match.group("ampm") or "").replace(".", "").lower()
    if minute > 59:
        raise DiningError("That time does not look valid. Please give a time like 7:30 pm or 19:30.")
    if ampm:
        if hour < 1 or hour > 12:
            raise DiningError("That time does not look valid. Please give a time like 7:30 pm or 19:30.")
        hour = 0 if (hour == 12 and ampm == "am") else (12 if (hour == 12 and ampm == "pm") else hour + (12 if ampm == "pm" else 0))
    else:
        if hour > 23 or (match.group("minute") is None):
            raise DiningError("Please include am/pm or minutes, for example 7:30 pm, 8 pm, or 19:30.")
    return (match.group("date"), hour, minute)


def calculate_meal_schedule(
    meal: str,
    requested_time: str,
    prep_minutes: int,
    at: datetime,
    stay: dict,
) -> dict:
    """Validates `requested_time` against meal hours, stay dates, and prep+5min lead time.

    Returns `{requestedFor, prepStartAt, prepMinutes, changeWindowMinutes, requestedForDisplay, prepStartAtDisplay}`.
    """
    normalized_meal = normalize_key(meal or "")
    if normalized_meal not in MEAL_SERVING_WINDOWS:
        raise DiningError("Please tell me which meal this is for: breakfast, lunch or dinner.")

    local_now = at.astimezone(HOTEL_TIMEZONE)
    raw = (requested_time or "").strip()
    if not raw:
        raise DiningError(
            f"Please tell me what time you would like your {normalized_meal} to be served "
            f"({MEAL_HOURS[normalized_meal]['served']})."
        )

    lead_minutes = prep_minutes + CHANGE_WINDOW_BUFFER_MINUTES
    earliest = _round_up_minute(local_now + timedelta(minutes=lead_minutes))

    if raw.lower() in _ASAP_TOKENS:
        asap_with_grace = _round_up_minute(local_now + timedelta(minutes=lead_minutes + CHANGE_WINDOW_BUFFER_MINUTES))
        win_start, win_end = _window_bounds(earliest.date(), normalized_meal)
        requested_dt = asap_with_grace if asap_with_grace <= win_end else earliest
        if requested_dt < win_start:
            requested_dt = win_start
        if requested_dt > win_end:
            raise DiningError(
                f"{normalized_meal.title()} is served {MEAL_HOURS[normalized_meal]['served']} and needs "
                f"{prep_minutes} minutes to prepare plus a {CHANGE_WINDOW_BUFFER_MINUTES}-minute change window, "
                f"so today's {normalized_meal} window has closed. Would you like to schedule it for tomorrow during your stay?"
            )
    else:
        date_token, hour, minute = _parse_clock(raw)
        if date_token is None:
            candidate = datetime(local_now.year, local_now.month, local_now.day, hour, minute, tzinfo=HOTEL_TIMEZONE)
            if candidate <= local_now:
                tomorrow_candidate = candidate + timedelta(days=1)
                if bookings_repo.is_stay_active(stay, tomorrow_candidate):
                    candidate = tomorrow_candidate
            requested_dt = candidate
        elif date_token.lower() == "today":
            requested_dt = datetime(local_now.year, local_now.month, local_now.day, hour, minute, tzinfo=HOTEL_TIMEZONE)
        elif date_token.lower() == "tomorrow":
            tmr = local_now.date() + timedelta(days=1)
            requested_dt = datetime(tmr.year, tmr.month, tmr.day, hour, minute, tzinfo=HOTEL_TIMEZONE)
        else:
            parsed_day = parse_iso_date(date_token)
            if not parsed_day:
                raise DiningError("Please give a valid date and time for your meal.")
            requested_dt = datetime(parsed_day.year, parsed_day.month, parsed_day.day, hour, minute, tzinfo=HOTEL_TIMEZONE)

        win_start, win_end = _window_bounds(requested_dt.date(), normalized_meal)
        if not (win_start <= requested_dt <= win_end):
            raise DiningError(
                f"{normalized_meal.title()} is served from {MEAL_HOURS[normalized_meal]['served']} (Sri Lanka time). "
                "Please choose a time within serving hours."
            )

    if not bookings_repo.is_stay_active(stay, requested_dt):
        raise DiningError("Please choose a meal time that falls within your confirmed stay.")

    prep_start_dt = requested_dt - timedelta(minutes=lead_minutes)
    if prep_start_dt < local_now:
        _, today_end = _window_bounds(local_now.date(), normalized_meal)
        if earliest <= today_end and bookings_repo.is_stay_active(stay, earliest):
            earliest_text = format_hotel_clock(earliest)
            raise DiningError(
                f"These dishes take {prep_minutes} minutes to prepare plus a {CHANGE_WINDOW_BUFFER_MINUTES}-minute "
                f"window for changes or cancellations, so the earliest we can serve them is {earliest_text} "
                f"(Sri Lanka time). What time from {earliest_text} onwards would you like?"
            )
        raise DiningError(
            f"These dishes need {prep_minutes} minutes to prepare plus a {CHANGE_WINDOW_BUFFER_MINUTES}-minute "
            f"change window, which goes past today's {normalized_meal} hours ({MEAL_HOURS[normalized_meal]['served']}). "
            "Would you like to schedule it for tomorrow during your stay?"
        )

    return {
        "requestedFor": requested_dt,
        "requestedForDisplay": format_hotel_clock_and_date(requested_dt),
        "prepMinutes": prep_minutes,
        "changeWindowMinutes": CHANGE_WINDOW_BUFFER_MINUTES,
        "prepStartAt": prep_start_dt,
        "prepStartAtDisplay": format_hotel_clock_and_date(prep_start_dt),
        "prepStartClock": format_hotel_clock(prep_start_dt),
    }
