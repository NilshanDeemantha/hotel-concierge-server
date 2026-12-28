"""What a guest wants ready in the room (an extra bed, a baby cot), kept on the booking and shown to the cleaning staff."""

from typing import Callable

from firebase_admin import firestore

from bookings.constants import MAX_REQUEST_CHARS, MAX_ROOM_REQUESTS
from core.enums import BookingStatus, Collection
from utils.text_utils import clean_single_line

OPEN_STATUSES = (BookingStatus.PAYMENT_PENDING, BookingStatus.CONFIRMED, BookingStatus.CHECKED_IN)


def _change_tx(tx, ref, text: str, add: bool, refuse: Callable[[int, str], Exception]) -> list[str]:
    booking = ref.get(transaction=tx).to_dict()
    if booking is None:
        raise refuse(404, "This booking could not be found.")
    if booking.get("status") not in OPEN_STATUSES:
        raise refuse(409, "This booking is over or cancelled, so its room requests cannot be changed.")

    saved = booking.get("roomRequests") or []
    others = [item for item in saved if item.casefold() != text.casefold()]
    already_there = len(others) < len(saved)
    if add == already_there:
        return saved
    if add and len(saved) >= MAX_ROOM_REQUESTS:
        raise refuse(409, f"A booking can have up to {MAX_ROOM_REQUESTS} room requests.")
    updated = [*saved, text] if add else others
    tx.update(ref, {"roomRequests": updated})
    return updated


def change(db, booking_id: str, request: object, add: bool, *, refuse: Callable[[int, str], Exception]) -> list[str]:
    """Adds or removes one request and returns the booking's list. `refuse(status, message)` builds the error to raise."""
    text = clean_single_line(request, MAX_REQUEST_CHARS + 1) if isinstance(request, str) else ""
    if not 0 < len(text) <= MAX_REQUEST_CHARS:
        raise refuse(400, f"Write the request in up to {MAX_REQUEST_CHARS} characters.")
    ref = db.collection(Collection.BOOKINGS).document(booking_id)
    return firestore.transactional(_change_tx)(db.transaction(), ref, text, add, refuse)
