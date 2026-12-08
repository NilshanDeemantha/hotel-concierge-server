"""Server-side validation of dining orders against the live `menuItems` collection."""

from core.errors import DiningError
from dining.constants import (
    COURSES,
    FUZZY_MIN_GAP,
    FUZZY_MIN_RATIO,
    MAX_ITEMS,
    MAX_NOTE_CHARS,
    MEALS,
)
from repositories import menu_repo
from utils.text_utils import clean_single_line, fuzzy_find, normalize_key


def _match_dish(want: str, pool: list[tuple[str, dict]]) -> tuple[tuple[str, dict] | None, list[str]]:
    return fuzzy_find(
        want,
        pool,
        get_id=lambda pair: pair[0],
        get_name=lambda pair: pair[1].get("name", ""),
        min_ratio=FUZZY_MIN_RATIO,
        min_gap=FUZZY_MIN_GAP,
    )


def validate_order(db, meal: str, dishes: list, special_requests: list | None = None) -> dict:
    """Validates a single-meal dining order (menu membership, availability, at most one dish per course)."""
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
    other_meal_pool = [(item_id, item) for item_id, item in menu_items if item.get("meal") != normalized_meal]

    chosen: list[dict] = []
    for want, note in asked:
        matched, ambiguous = _match_dish(want, same_meal_pool)
        if ambiguous:
            raise DiningError(f'I am not sure which dish you mean by "{want}": {ambiguous[0]} or {ambiguous[1]}?')
        if not matched:
            elsewhere, _ = _match_dish(want, other_meal_pool)
            if elsewhere:
                raise DiningError(
                    f"{elsewhere[1]['name']} is on the {elsewhere[1]['meal']} menu, "
                    f"not the {normalized_meal} menu. An order is for one meal only."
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
            "specialRequest": note,
        })

    course_order = list(COURSES)
    for course, label in COURSES.items():
        duplicates = [item["name"] for item in chosen if item["course"] == course]
        if len(duplicates) > 1:
            raise DiningError(
                f"You can order only one {label} at a time, but you chose {' and '.join(duplicates)}. Which one would you like?"
            )

    chosen.sort(key=lambda item: course_order.index(item["course"]) if item["course"] in COURSES else len(COURSES))
    return {"meal": normalized_meal, "items": chosen, "totalLKR": sum(item["priceLKR"] for item in chosen)}
