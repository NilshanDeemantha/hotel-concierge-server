"""Admin room persistence handler."""

from firebase_admin import firestore

from admin.room_validation import validate_room
from core.errors import AdminError
from repositories import rooms_repo


def save_room(body: dict) -> dict:
    """Validates room fields, verifies room number uniqueness, and creates/updates `rooms/{id}`."""
    fields = validate_room(body)
    room_id = fields.pop("id")
    db = firestore.client()
    if rooms_repo.is_room_number_taken(db, fields["number"], exclude_room_id=room_id):
        raise AdminError(409, "Room number already in use.")
    return {"room": rooms_repo.upsert_room(db, room_id, fields)}
