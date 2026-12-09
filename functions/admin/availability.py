"""Admin availability update handler for `availability/<roomId>_<YYYY-MM>` documents."""

from datetime import date

from firebase_admin import firestore

from admin.constants import AVAILABILITY_STATUSES, MAX_AVAILABILITY_NOTE_CHARS
from core.enums import AvailabilityStatus, Collection
from core.errors import AdminError
from repositories import availability_repo as repo


def parse_nights(start: object, end: object) -> list[date]:
    """Parses admin availability dates, raising AdminError(400) on invalid input."""
    return repo.parse_nights(start, end, error_factory=lambda msg: AdminError(400, msg))


def plan_changes(existing: dict[str, dict], room_id: str, nights: list[date], status: str, note: str | None):
    """Computes availability changes, raising AdminError(409) if any target night is already taken."""
    return repo.plan_changes(
        existing,
        room_id,
        nights,
        status,
        note,
        conflict_factory=lambda msg: AdminError(409, msg),
    )


def _apply_tx(transaction, db, room_id: str, nights: list[date], status: str, note: str | None) -> None:
    refs, existing = repo.read_months_tx(transaction, db, room_id, nights)
    plan = plan_changes(existing, room_id, nights, status, note)
    repo.write_plan_tx(transaction, refs, room_id, plan)


def set_availability(body: dict) -> dict:
    """Validates and transactionally updates a room's availability across one or more nights."""
    room_id = body.get("roomId")
    status = body.get("status")
    note = body.get("note")

    if status not in AVAILABILITY_STATUSES:
        raise AdminError(400, "Status must be booked, blocked or free.")
    if note is not None and (not isinstance(note, str) or len(note) > MAX_AVAILABILITY_NOTE_CHARS):
        raise AdminError(400, f"Note must be text of at most {MAX_AVAILABILITY_NOTE_CHARS} characters.")
    if not isinstance(room_id, str) or not room_id:
        raise AdminError(400, "Invalid room id.")

    nights = parse_nights(body.get("from"), body.get("to"))
    db = firestore.client()
    room = db.collection(Collection.ROOMS).document(room_id).get()
    if not room.exists:
        raise AdminError(404, "Room not found.")
    if status != AvailabilityStatus.FREE and not (room.to_dict() or {}).get("active"):
        raise AdminError(409, "Room is inactive.")

    firestore.transactional(_apply_tx)(db.transaction(), db, room_id, nights, status, note)
    return {"nights": len(nights)}
