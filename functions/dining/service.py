"""Dining request persistence for guests currently in-stay."""

from datetime import datetime

from firebase_admin import firestore
from google.api_core.exceptions import AlreadyExists
from google.cloud.firestore_v1.base_query import FieldFilter

from core.config import DINING_REQUEST_RETENTION
from core.enums import Collection, DiningRequestStatus
from core.errors import DiningError
from dining.constants import MAX_OPEN_PER_GUEST, NO_ACTIVE_STAY_ERROR, SERVICES
from dining.validation import validate_order
from repositories import bookings_repo, users_repo
from utils.datetime_utils import hotel_now, utc_now
from utils.text_utils import stable_sha1_id


def now() -> datetime:
    """Current hotel timestamp (patchable seam for deterministic tests)."""
    return hotel_now()


def active_stay(db, uid: str, at: datetime | None = None) -> dict | None:
    """Returns the guest's confirmed stay covering `at` (defaults to current hotel time)."""
    return bookings_repo.find_active_stay(db, uid, at or now())


def request_id(message_id: str) -> str:
    """Deterministic dining request document ID per guest message."""
    return f"{message_id}-dining"


def create_request(
    db,
    *,
    uid: str,
    conversation_id: str,
    message_id: str,
    meal: str,
    dishes: list,
    service: str,
    special_requests: list | None = None,
) -> dict:
    """Re-validates the order and active stay, then idempotently persists a `diningRequests` document."""
    normalized_service = (service or "").strip().lower()
    if normalized_service not in SERVICES:
        raise DiningError(
            "Please tell me whether the food should be brought to your room or whether you will come to the restaurant."
        )

    order = validate_order(db, meal, dishes, special_requests)
    stay = active_stay(db, uid, now())
    if not stay:
        raise DiningError(NO_ACTIVE_STAY_ERROR)

    doc_id = request_id(message_id)
    ref = db.collection(Collection.DINING_REQUESTS).document(doc_id)
    existing = ref.get()
    if existing.exists:
        return {**existing.to_dict(), "alreadyRequested": True}

    open_requests = [
        snap
        for snap in db.collection(Collection.DINING_REQUESTS).where(filter=FieldFilter("uid", "==", uid)).stream()
        if (snap.to_dict() or {}).get("status") == DiningRequestStatus.REQUESTED
    ]
    if len(open_requests) >= MAX_OPEN_PER_GUEST:
        raise DiningError("You already have several dining requests waiting. Please wait for those first.")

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

    return request
