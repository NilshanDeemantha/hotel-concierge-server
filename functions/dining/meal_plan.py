"""Meal-plan coverage evaluation (`BB`, `HB`, `FB`) for in-stay dining orders."""

from datetime import date, datetime

from google.cloud.firestore_v1.base_query import FieldFilter

from core.config import HOTEL_TIMEZONE
from core.enums import Collection, DiningRequestStatus, Meal, MealPlan, meal_plan_label
from utils.datetime_utils import parse_iso_date


def _resolve_plan(stay: dict) -> MealPlan:
    raw = (stay.get("mealPlan") or "").strip().upper()
    try:
        return MealPlan(raw)
    except ValueError:
        return MealPlan.BB


def _party_size(stay: dict) -> int:
    adults = int(stay.get("adults") or 0)
    children = int(stay.get("children") or 0)
    return max(1, adults + children)


def _stay_nights(stay: dict) -> int:
    raw_nights = stay.get("nights")
    if isinstance(raw_nights, int) and raw_nights > 0:
        return raw_nights
    start = parse_iso_date(stay.get("checkIn"))
    end = parse_iso_date(stay.get("checkOut"))
    if start and end and end > start:
        return (end - start).days
    return 1


def _to_hotel_dt(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value.astimezone(HOTEL_TIMEZONE) if value.tzinfo else value.replace(tzinfo=HOTEL_TIMEZONE)
    return None


def _service_day_iso(value: object) -> str:
    dt = _to_hotel_dt(value)
    if dt:
        return dt.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str) and len(value) >= 10:
        return value[:10]
    return ""


def _sort_key(pair: tuple[str, dict]) -> tuple[float, float, str]:
    doc_id, data = pair
    req_dt = _to_hotel_dt(data.get("requestedFor"))
    created_dt = _to_hotel_dt(data.get("createdAt"))
    req_ts = req_dt.timestamp() if req_dt else float("inf")
    created_ts = created_dt.timestamp() if created_dt else (req_ts if req_dt else float("inf"))
    return (req_ts, created_ts, doc_id)


def list_booking_dining_requests(db, booking_id: str) -> list[tuple[str, dict]]:
    """Returns all `(doc_id, data)` dining requests linked to `booking_id`."""
    if not booking_id:
        return []
    snaps = db.collection(Collection.DINING_REQUESTS).where(filter=FieldFilter("bookingId", "==", booking_id)).stream()
    return [(snap.id, snap.to_dict() or {}) for snap in snaps]


def evaluate_booking_dining_coverage(stay: dict, requests: list[tuple[str, dict]]) -> dict[str, dict]:
    """Deterministically classifies each non-cancelled dining order as package-included or extra billable."""
    plan = _resolve_plan(stay)
    board_label = meal_plan_label(plan.value) or "Bed & Breakfast"
    party = _party_size(stay)
    nights = _stay_nights(stay)
    stay_cap = nights * party

    active = [
        (doc_id, data)
        for doc_id, data in requests
        if data.get("status") != DiningRequestStatus.CANCELLED
    ]
    active.sort(key=_sort_key)

    breakfast_by_day: dict[str, int] = {}
    breakfast_total = 0
    extra_by_day: dict[str, int] = {}
    extra_total = 0
    fb_by_day: dict[tuple[str, str], int] = {}
    fb_total: dict[str, int] = {Meal.LUNCH: 0, Meal.DINNER: 0}

    results: dict[str, dict] = {}
    for doc_id, data in active:
        meal = (data.get("meal") or "").strip().lower()
        total_lkr = int(data.get("totalLKR") or 0)
        day_key = _service_day_iso(data.get("requestedFor"))

        if meal == Meal.BREAKFAST:
            if breakfast_by_day.get(day_key, 0) < party and breakfast_total < stay_cap:
                included = True
                breakfast_by_day[day_key] = breakfast_by_day.get(day_key, 0) + 1
                breakfast_total += 1
                reason = f"Included in your {board_label} booking package"
            else:
                included = False
                reason = f"This additional breakfast exceeds your {board_label} package allowance"
        elif plan == MealPlan.BB:
            included = False
            reason = f"{meal.title()} is outside your {board_label} booking package"
        elif plan == MealPlan.HB:
            if extra_by_day.get(day_key, 0) < party and extra_total < stay_cap:
                included = True
                extra_by_day[day_key] = extra_by_day.get(day_key, 0) + 1
                extra_total += 1
                reason = f"Included in your {board_label} booking package (1 extra meal per guest per night)"
            else:
                included = False
                reason = f"This {meal} exceeds your {board_label} allowance (1 extra meal per guest per night)"
        else:
            if fb_by_day.get((meal, day_key), 0) < party and fb_total.get(meal, 0) < stay_cap:
                included = True
                fb_by_day[(meal, day_key)] = fb_by_day.get((meal, day_key), 0) + 1
                fb_total[meal] = fb_total.get(meal, 0) + 1
                reason = f"Included in your {board_label} booking package"
            else:
                included = False
                reason = f"This additional {meal} exceeds your {board_label} package allowance"

        results[doc_id] = {
            "mealPlan": plan.value,
            "mealPlanLabel": board_label,
            "includedInMealPlan": included,
            "billableLKR": 0 if included else total_lkr,
            "billingNote": reason,
        }
    return results


def preview_order_coverage(
    db,
    stay: dict,
    *,
    meal: str,
    requested_for: datetime,
    total_lkr: int,
    candidate_doc_id: str = "__preview__",
    exclude_doc_id: str = "",
) -> dict:
    """Evaluates whether a prospective or updated dining order is covered by `stay`'s meal plan."""
    booking_id = stay.get("bookingId") or ""
    existing = [
        (doc_id, data)
        for doc_id, data in list_booking_dining_requests(db, booking_id)
        if doc_id not in (exclude_doc_id, candidate_doc_id)
    ]
    candidate = (
        candidate_doc_id,
        {
            "meal": meal,
            "requestedFor": requested_for,
            "createdAt": requested_for,
            "totalLKR": total_lkr,
            "status": DiningRequestStatus.REQUESTED,
        },
    )
    evaluated = evaluate_booking_dining_coverage(stay, [*existing, candidate])
    return evaluated[candidate_doc_id]


def reconcile_booking_dining_coverage(db, stay: dict) -> dict[str, dict]:
    """Re-evaluates and syncs `includedInMealPlan` / `billableLKR` across active dining orders for `stay`."""
    booking_id = stay.get("bookingId") or ""
    if not booking_id:
        return {}
    requests = list_booking_dining_requests(db, booking_id)
    evaluated = evaluate_booking_dining_coverage(stay, requests)
    existing_by_id = dict(requests)
    for doc_id, coverage in evaluated.items():
        current = existing_by_id.get(doc_id) or {}
        if (
            current.get("includedInMealPlan") != coverage["includedInMealPlan"]
            or current.get("billableLKR") != coverage["billableLKR"]
            or current.get("mealPlan") != coverage["mealPlan"]
        ):
            db.collection(Collection.DINING_REQUESTS).document(doc_id).update({
                "mealPlan": coverage["mealPlan"],
                "includedInMealPlan": coverage["includedInMealPlan"],
                "billableLKR": coverage["billableLKR"],
            })
    return evaluated
