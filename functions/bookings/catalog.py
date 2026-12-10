"""Room catalog listing, availability search, and unseen room photo selection."""

from bookings.constants import MAX_PHOTOS_PER_REPLY, PHOTO_URL_PREFIXES
from bookings.validation import parse_stay
from core.enums import Collection
from core.errors import BookingError
from repositories import availability_repo, rooms_repo


def list_rooms(db) -> dict:
    """Lists every active bookable room grouped by room type."""
    by_type: dict[str, list[dict]] = {}
    for room_id, data in rooms_repo.list_active_rooms(db):
        by_type.setdefault(data.get("type", "Other"), []).append(rooms_repo.room_view(room_id, data))
    return {"roomTypes": by_type}


def find_rooms(db, check_in: str, check_out: str, room_type: str = "", guests: int = 0) -> dict:
    """Finds active rooms free across every night of the stay (optionally filtered by type and head count)."""
    nights = parse_stay(check_in, check_out)
    taken = availability_repo.fetch_taken_days(db, nights)
    words = set(room_type.lower().split())
    # Every word must name the room: its type, name or number ("Standard Room", "standard", "Room 001", "001").
    rooms = [
        (room_id, data)
        for room_id, data in rooms_repo.list_active_rooms(db)
        if words <= set(f"{room_id} {data.get('type', '')} {data.get('name', '')} {data.get('number', '')}".lower().split())
    ]
    if not rooms and words:
        raise BookingError(
            f'No room or room type is called "{room_type.strip()}". Leave room_type empty to see every free room.'
        )
    min_guests = guests if type(guests) is int and guests > 0 else 0
    free: list[dict] = []

    for room_id, data in rooms:
        if min_guests and rooms_repo.room_max_guests(data) < min_guests:
            continue
        is_taken = any(
            availability_repo.day_key(night) in taken.get(availability_repo.doc_id(room_id, night), {})
            for night in nights
        )
        if is_taken:
            continue
        view = rooms_repo.room_view(room_id, data)
        entry = {**view, "totalLKR": view["pricePerNightLKR"] * len(nights)}
        if "halfBoardPricePerNightLKR" in view:
            entry["halfBoardTotalLKR"] = view["halfBoardPricePerNightLKR"] * len(nights)
        if "fullBoardPricePerNightLKR" in view:
            entry["fullBoardTotalLKR"] = view["fullBoardPricePerNightLKR"] * len(nights)
        free.append(entry)

    return {"checkIn": check_in, "checkOut": check_out, "nights": len(nights), "freeRooms": free}


def room_photos(db, ref: str, already_sent: frozenset[str] | set[str] = frozenset()) -> dict:
    """Selects up to MAX_PHOTOS_PER_REPLY unseen photos for the referenced room."""
    room_id = rooms_repo.resolve_active_room_id(db, ref)
    room = db.collection(Collection.ROOMS).document(room_id).get().to_dict() or {}
    urls = [url for url in room.get("photos", []) if isinstance(url, str) and url.startswith(PHOTO_URL_PREFIXES)]
    if not urls:
        raise BookingError("There are no photos of that room yet.")

    unseen = [url for url in urls if url not in already_sent]
    if not unseen:
        raise BookingError("You have already been sent all the photos of that room.")

    chosen = unseen[:MAX_PHOTOS_PER_REPLY]
    return {
        "room": room.get("name") or room.get("type", ""),
        "number": room.get("number", ""),
        "urls": chosen,
        "total": len(urls),
        "remaining": len(unseen) - len(chosen),
    }
