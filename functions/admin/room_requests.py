"""Admin and front-desk changes to what a guest wants ready in the room."""

from firebase_admin import firestore

from admin.constants import ROOM_ID_RE
from bookings import room_requests
from core.errors import AdminError


def change_room_request(body: dict) -> dict:
    booking_id, add = body.get("bookingId"), body.get("add")
    if not isinstance(booking_id, str) or not ROOM_ID_RE.fullmatch(booking_id):
        raise AdminError(400, "Pick a booking first.")
    if not isinstance(add, bool):
        raise AdminError(400, "add must be true or false.")
    return {
        "roomRequests": room_requests.change(firestore.client(), booking_id, body.get("request"), add, refuse=AdminError)
    }
