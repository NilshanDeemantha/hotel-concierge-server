"""Firestore queries for the `bookings` collection."""

from datetime import datetime

from google.cloud.firestore_v1.base_query import FieldFilter

from core.config import DEFAULT_CHECK_IN_TIME, DEFAULT_CHECK_OUT_TIME
from core.enums import BookingStatus, Collection
from core.errors import BookingError
from utils.datetime_utils import parse_hotel_moment


def list_guest_bookings(db, uid: str) -> list[tuple[str, dict]]:
    """Returns all `(booking_id, data)` pairs belonging to `uid`."""
    snaps = db.collection(Collection.BOOKINGS).where(filter=FieldFilter("uid", "==", uid)).stream()
    return [(snap.id, snap.to_dict() or {}) for snap in snaps]


def find_guest_booking_by_reference(db, uid: str, reference: str) -> dict:
    """Finds a guest's booking by reference code (case-insensitive) or raises BookingError."""
    key = (reference or "").strip().upper()
    for booking_id, data in list_guest_bookings(db, uid):
        if data.get("reference") == key:
            return {**data, "bookingId": booking_id}
    raise BookingError("I could not find a booking with that reference.")


def is_stay_active(booking_data: dict, at: datetime) -> bool:
    """Returns True if `booking_data` is an active stay (`confirmed` or `checked_in`) covering `at`."""
    status = booking_data.get("status")
    if status not in (BookingStatus.CONFIRMED, BookingStatus.CHECKED_IN):
        return False
    start = parse_hotel_moment(booking_data.get("checkIn"), booking_data.get("checkInTime"), DEFAULT_CHECK_IN_TIME)
    end = parse_hotel_moment(booking_data.get("checkOut"), booking_data.get("checkOutTime"), DEFAULT_CHECK_OUT_TIME)
    if not (start and end):
        return False
    if status == BookingStatus.CHECKED_IN:
        return start.replace(hour=0, minute=0, second=0, microsecond=0) <= at <= end
    return start <= at <= end


def find_active_stay(db, uid: str, at: datetime) -> dict | None:
    """Returns the guest's confirmed booking currently in progress at `at`, or None."""
    for booking_id, data in list_guest_bookings(db, uid):
        if is_stay_active(data, at):
            return {**data, "bookingId": booking_id}
    return None


def get_booking(db, booking_id: str) -> dict | None:
    """Fetches a single booking document by ID, returning None if not found."""
    if not booking_id:
        return None
    snap = db.collection(Collection.BOOKINGS).document(booking_id).get()
    if not snap.exists:
        return None
    data = snap.to_dict() or {}
    return {**data, "bookingId": data.get("bookingId") or snap.id}


def list_confirmed_checkins_on(db, check_in_iso: str) -> list[dict]:
    """Returns confirmed bookings whose `checkIn` date equals `check_in_iso` (single-field query, no composite index)."""
    snaps = db.collection(Collection.BOOKINGS).where(filter=FieldFilter("checkIn", "==", check_in_iso)).stream()
    found: list[dict] = []
    for snap in snaps:
        data = snap.to_dict() or {}
        if data.get("status") == BookingStatus.CONFIRMED:
            found.append({**data, "bookingId": data.get("bookingId") or snap.id})
    return found


def list_confirmed_checkouts_on(db, check_out_iso: str) -> list[dict]:
    """Returns active/completed bookings (`confirmed`, `checked_in`, `checked_out`) checking out on `check_out_iso`."""
    allowed = (BookingStatus.CONFIRMED, BookingStatus.CHECKED_IN, BookingStatus.CHECKED_OUT)
    snaps = db.collection(Collection.BOOKINGS).where(filter=FieldFilter("checkOut", "==", check_out_iso)).stream()
    found: list[dict] = []
    for snap in snaps:
        data = snap.to_dict() or {}
        if data.get("status") in allowed:
            found.append({**data, "bookingId": data.get("bookingId") or snap.id})
    return found
