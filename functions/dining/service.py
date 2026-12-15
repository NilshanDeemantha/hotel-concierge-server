"""Dining request persistence, modification, and cancellation for guests currently in-stay."""

from datetime import datetime

from firebase_admin import firestore
from google.api_core.exceptions import AlreadyExists
from google.cloud.firestore_v1.base_query import FieldFilter

from core.config import DINING_REQUEST_RETENTION, HOTEL_TIMEZONE
from core.enums import Collection, DiningRequestStatus
from core.errors import DiningError
from dining import meal_plan
from dining.constants import (
    ACTIVE_DINING_STATUSES,
    MAX_OPEN_PER_GUEST,
    NO_ACTIVE_STAY_ERROR,
    SERVICES,
)
from dining.validation import calculate_meal_schedule, validate_order
from repositories import bookings_repo, users_repo
from utils.datetime_utils import format_hotel_clock, hotel_now, utc_now
from utils.text_utils import stable_sha1_id


def now() -> datetime:
    """Current hotel timestamp (patchable seam for deterministic tests)."""
    return hotel_now()


def active_stay(db, uid: str, at: datetime | None = None) -> dict | None:
    """Returns the guest's confirmed stay covering `at` (defaults to current hotel time)."""
    return bookings_repo.find_active_stay(db, uid, at or now())


def request_id(message_id: str, order: dict, requested_for: datetime, service: str) -> str:
    """Deterministic dining request document ID per distinct order in a guest message, so a retry never orders twice."""
    dishes = sorted(f"{item['id']}:{item['specialRequest']}" for item in order["items"])
    key = stable_sha1_id(order["meal"], *dishes, requested_for.isoformat(), service, length=10)
    return f"{message_id}-dining-{key}"


def _as_hotel_datetime(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value.astimezone(HOTEL_TIMEZONE) if value.tzinfo else value.replace(tzinfo=HOTEL_TIMEZONE)
    return None


def list_guest_active_requests(db, uid: str) -> list[tuple[str, dict]]:
    """Returns active (`requested` or `preparing`) dining requests belonging to `uid`."""
    snaps = db.collection(Collection.DINING_REQUESTS).where(filter=FieldFilter("uid", "==", uid)).stream()
    active: list[tuple[str, dict]] = []
    for snap in snaps:
        data = snap.to_dict() or {}
        if data.get("status") in ACTIVE_DINING_STATUSES:
            active.append((snap.id, data))
    return active


def _find_guest_request(db, uid: str, reference: str) -> tuple[str, dict]:
    key = (reference or "").strip().upper()
    if not key:
        raise DiningError("Please give me the dining request reference (for example DR-XXXXXX).")
    snaps = db.collection(Collection.DINING_REQUESTS).where(filter=FieldFilter("uid", "==", uid)).stream()
    for snap in snaps:
        data = snap.to_dict() or {}
        if (data.get("reference") or "").upper() == key:
            return snap.id, data
    raise DiningError("I could not find a dining request with that reference on your account.")


def _assert_change_allowed(request_data: dict, current_time: datetime, action: str) -> None:
    status = request_data.get("status")
    if status == DiningRequestStatus.PREPARING:
        raise DiningError(f"The restaurant has already started preparing this order, so it can no longer be {action}.")
    if status == DiningRequestStatus.SERVED:
        raise DiningError(f"This dining order has already been served and can no longer be {action}.")
    if status == DiningRequestStatus.CANCELLED:
        raise DiningError("This dining request has already been cancelled.")
    if status != DiningRequestStatus.REQUESTED:
        raise DiningError(f"This dining request can no longer be {action}.")

    prep_start = _as_hotel_datetime(request_data.get("prepStartAt"))
    if prep_start and current_time.astimezone(HOTEL_TIMEZONE) >= prep_start:
        raise DiningError(
            f"The {format_hotel_clock(prep_start)} cutoff has passed and the kitchen is starting preparation, "
            f"so this order can no longer be {action}."
        )


def create_request(
    db,
    *,
    uid: str,
    conversation_id: str,
    message_id: str,
    meal: str,
    dishes: list,
    service: str,
    requested_time: str,
    special_requests: list | None = None,
) -> dict:
    """Re-validates the order, requested serving time, and active stay, then idempotently persists a `diningRequests` doc."""
    normalized_service = (service or "").strip().lower()
    if normalized_service not in SERVICES:
        raise DiningError(
            "Please tell me whether the food should be brought to your room or whether you will come to the restaurant."
        )

    current_time = now()
    order = validate_order(db, meal, dishes, special_requests)
    stay = active_stay(db, uid, current_time)
    if not stay:
        raise DiningError(NO_ACTIVE_STAY_ERROR)

    schedule = calculate_meal_schedule(order["meal"], requested_time, order["prepMinutes"], current_time, stay)

    doc_id = request_id(message_id, order, schedule["requestedFor"], normalized_service)
    ref = db.collection(Collection.DINING_REQUESTS).document(doc_id)
    existing = ref.get()
    if existing.exists:
        return {**existing.to_dict(), "alreadyRequested": True}

    open_requests = list_guest_active_requests(db, uid)
    if len(open_requests) >= MAX_OPEN_PER_GUEST:
        raise DiningError("You already have several dining requests waiting. Please wait for those first.")

    coverage = meal_plan.preview_order_coverage(
        db,
        stay,
        meal=order["meal"],
        requested_for=schedule["requestedFor"],
        total_lkr=order["totalLKR"],
        candidate_doc_id=doc_id,
    )

    request = {
        "uid": uid,
        "conversationId": conversation_id,
        "messageId": message_id,
        "guestName": users_repo.get_guest_name(db, uid),
        "reference": f"DR-{stable_sha1_id(ref.id, length=6).upper()}",
        "meal": order["meal"],
        "service": normalized_service,
        "items": order["items"],
        "totalLKR": order["totalLKR"],
        "mealPlan": coverage["mealPlan"],
        "includedInMealPlan": coverage["includedInMealPlan"],
        "billableLKR": coverage["billableLKR"],
        "prepMinutes": schedule["prepMinutes"],
        "changeWindowMinutes": schedule["changeWindowMinutes"],
        "requestedFor": schedule["requestedFor"],
        "prepStartAt": schedule["prepStartAt"],
        "roomId": stay["roomId"],
        "roomNumber": stay["roomNumber"],
        "bookingId": stay["bookingId"],
        "bookingReference": stay["reference"],
        "status": DiningRequestStatus.REQUESTED,
    }

    try:
        ref.create({
            **request,
            "createdAt": firestore.SERVER_TIMESTAMP,
            "updatedAt": firestore.SERVER_TIMESTAMP,
            "expireAt": utc_now() + DINING_REQUEST_RETENTION,
        })
    except AlreadyExists:
        return {**ref.get().to_dict(), "alreadyRequested": True}

    meal_plan.reconcile_booking_dining_coverage(db, stay)
    return request


def update_request(
    db,
    *,
    uid: str,
    reference: str,
    dishes: list,
    service: str = "",
    requested_time: str = "",
    special_requests: list | None = None,
) -> dict:
    """Updates dishes, service, or serving time on an open dining request before `prepStartAt`."""
    current_time = now()
    doc_id, existing = _find_guest_request(db, uid, reference)
    _assert_change_allowed(existing, current_time, "changed")

    stay = active_stay(db, uid, current_time)
    if not stay:
        raise DiningError(NO_ACTIVE_STAY_ERROR)

    normalized_service = (service or existing.get("service") or "").strip().lower()
    if normalized_service not in SERVICES:
        raise DiningError(
            "Please tell me whether the food should be brought to your room or whether you will come to the restaurant."
        )

    order = validate_order(db, existing["meal"], dishes, special_requests)
    if (requested_time or "").strip():
        schedule = calculate_meal_schedule(order["meal"], requested_time, order["prepMinutes"], current_time, stay)
    else:
        existing_for = _as_hotel_datetime(existing.get("requestedFor"))
        if not existing_for:
            raise DiningError("Please tell me what time you would like your meal to be served.")
        schedule = calculate_meal_schedule(
            order["meal"],
            f"{existing_for:%Y-%m-%d %H:%M}",
            order["prepMinutes"],
            current_time,
            stay,
        )

    coverage = meal_plan.preview_order_coverage(
        db,
        stay,
        meal=order["meal"],
        requested_for=schedule["requestedFor"],
        total_lkr=order["totalLKR"],
        candidate_doc_id=doc_id,
        exclude_doc_id=doc_id,
    )

    updates = {
        "service": normalized_service,
        "items": order["items"],
        "totalLKR": order["totalLKR"],
        "mealPlan": coverage["mealPlan"],
        "includedInMealPlan": coverage["includedInMealPlan"],
        "billableLKR": coverage["billableLKR"],
        "prepMinutes": schedule["prepMinutes"],
        "changeWindowMinutes": schedule["changeWindowMinutes"],
        "requestedFor": schedule["requestedFor"],
        "prepStartAt": schedule["prepStartAt"],
    }
    db.collection(Collection.DINING_REQUESTS).document(doc_id).update({
        **updates,
        "updatedAt": firestore.SERVER_TIMESTAMP,
    })
    meal_plan.reconcile_booking_dining_coverage(db, stay)
    return {**existing, **updates}


def cancel_request(db, *, uid: str, reference: str) -> dict:
    """Cancels a guest's open dining request before `prepStartAt`."""
    current_time = now()
    doc_id, existing = _find_guest_request(db, uid, reference)
    _assert_change_allowed(existing, current_time, "cancelled")

    db.collection(Collection.DINING_REQUESTS).document(doc_id).update({
        "status": DiningRequestStatus.CANCELLED,
        "cancelledAt": firestore.SERVER_TIMESTAMP,
        "updatedAt": firestore.SERVER_TIMESTAMP,
    })
    stay = bookings_repo.get_booking(db, existing.get("bookingId") or "")
    if stay:
        meal_plan.reconcile_booking_dining_coverage(db, stay)
    return {**existing, "status": DiningRequestStatus.CANCELLED}
