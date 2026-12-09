"""Firestore queries and mutations for the `rooms` collection."""

from firebase_admin import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from core.config import DEFAULT_CHECK_IN_TIME, DEFAULT_CHECK_OUT_TIME, MAX_ROOMS_QUERY
from core.enums import Collection
from core.errors import BookingError


def room_view(room_id: str, data: dict) -> dict:
    """Formats a raw room document into the public/tool-facing schema."""
    return {
        "roomId": room_id,
        "number": data.get("number", ""),
        "name": data.get("name", ""),
        "type": data.get("type", ""),
        "pricePerNightLKR": data.get("price", 0),
        "features": data.get("amenities", []),
        "checkInTime": data.get("checkIn", DEFAULT_CHECK_IN_TIME),
        "checkOutTime": data.get("checkOut", DEFAULT_CHECK_OUT_TIME),
        "notice": data.get("notice", ""),
    }


def get_room(db, room_id: str) -> dict | None:
    """Fetches a room document by ID, returning its dict or None if missing."""
    if not room_id:
        return None
    snap = db.collection(Collection.ROOMS).document(room_id).get()
    return (snap.to_dict() or {}) if snap.exists else None


def list_active_rooms(db) -> list[tuple[str, dict]]:
    """Returns active rooms sorted by room number."""
    rooms = [(snap.id, snap.to_dict() or {}) for snap in db.collection(Collection.ROOMS).limit(MAX_ROOMS_QUERY).stream()]
    return sorted((item for item in rooms if item[1].get("active")), key=lambda item: item[1].get("number", ""))


def resolve_active_room_id(db, ref: str) -> str:
    """Resolves a room reference (number, id, or exact name) to its Firestore document ID."""
    key = (ref or "").strip().lower()
    rooms = list_active_rooms(db)
    found = [room_id for room_id, data in rooms if key in (room_id.lower(), str(data.get("number", "")).lower())]
    found = found or [room_id for room_id, data in rooms if key and key == str(data.get("name", "")).lower()]
    if not found:
        raise BookingError("I could not find that room. Check the available rooms again and use the room number.")
    if len(found) > 1:
        raise BookingError("More than one room has that name. Please use the room number.")
    return found[0]


def is_room_number_taken(db, number: str, *, exclude_room_id: str) -> bool:
    """Returns True if another room document already uses `number`."""
    hits = db.collection(Collection.ROOMS).where(filter=FieldFilter("number", "==", number)).stream()
    return any(hit.id != exclude_room_id for hit in hits)


def upsert_room(db, room_id: str, fields: dict) -> dict:
    """Creates or updates a room document under `room_id` and returns its view."""
    ref = db.collection(Collection.ROOMS).document(room_id)
    payload = {**fields, "updatedAt": firestore.SERVER_TIMESTAMP}
    if ref.get().exists:
        ref.set(payload, merge=True)
    else:
        ref.set({**payload, "createdAt": firestore.SERVER_TIMESTAMP})
    return {"id": room_id, **fields}
