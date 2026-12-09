"""Firestore persistence and conflict-planning helpers for the `availability` collection."""

from datetime import date
from typing import Callable

from firebase_admin import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from core.enums import AvailabilityStatus, Collection
from utils.datetime_utils import expand_nights, parse_iso_date

MAX_AVAILABILITY_NIGHTS = 60
AVAILABILITY_STATUSES = AvailabilityStatus.values()


def doc_id(room_id: str, day: date) -> str:
    """Monthly availability document ID: `<roomId>_<YYYY-MM>`."""
    return f"{room_id}_{day:%Y-%m}"


def day_key(day: date) -> str:
    """Two-digit day key inside a monthly availability document's `days` map."""
    return f"{day:%d}"


def parse_nights(
    start: object,
    end: object,
    *,
    error_factory: Callable[[str], Exception],
    max_nights: int = MAX_AVAILABILITY_NIGHTS,
) -> list[date]:
    """Parses and validates a `[start, end)` range of nights, raising `error_factory(msg)` on error."""
    first, last = parse_iso_date(start), parse_iso_date(end)
    if first is None or last is None:
        raise error_factory("Dates must be valid YYYY-MM-DD.")
    if first >= last:
        raise error_factory("End date must be after start date.")
    if (last - first).days > max_nights:
        raise error_factory(f"At most {max_nights} nights at a time.")
    return expand_nights(first, last)


def plan_changes(
    existing: dict[str, dict],
    room_id: str,
    nights: list[date],
    status: str,
    note: str | None,
    *,
    conflict_factory: Callable[[str], Exception],
) -> dict[str, dict[str, dict | None]]:
    """Computes per-month day updates or raises `conflict_factory(msg)` if a night is already taken."""
    plan: dict[str, dict[str, dict | None]] = {}
    for night in nights:
        month_doc_id = doc_id(room_id, night)
        key = day_key(night)
        taken = key in existing.get(month_doc_id, {})
        if status == AvailabilityStatus.FREE:
            if taken:
                plan.setdefault(month_doc_id, {})[key] = None
            continue
        if taken:
            raise conflict_factory(f"Room is already taken on {night:%Y-%m-%d}.")
        entry = {"status": str(status), **({"note": note} if note else {})}
        plan.setdefault(month_doc_id, {})[key] = entry
    return plan


def read_months_tx(transaction, db, room_id: str, nights: list[date]) -> tuple[dict, dict[str, dict]]:
    """Reads all availability month documents touched by `nights` inside a Firestore transaction."""
    doc_ids = list(dict.fromkeys(doc_id(room_id, night) for night in nights))
    refs = {month_doc_id: db.collection(Collection.AVAILABILITY).document(month_doc_id) for month_doc_id in doc_ids}
    existing: dict[str, dict] = {}
    for month_doc_id, ref in refs.items():
        snap = ref.get(transaction=transaction)
        existing[month_doc_id] = (snap.to_dict() or {}).get("days", {}) if snap.exists else {}
    return refs, existing


def write_plan_tx(transaction, refs: dict, room_id: str, plan: dict[str, dict[str, dict | None]]) -> None:
    """Writes planned day additions/deletions inside an active Firestore transaction."""
    for month_doc_id, days in plan.items():
        serialized = {k: firestore.DELETE_FIELD if v is None else v for k, v in days.items()}
        transaction.set(
            refs[month_doc_id],
            {"roomId": room_id, "month": month_doc_id[-7:], "days": serialized},
            merge=True,
        )


def release_booking_nights_tx(transaction, db, room_id: str, booking_id: str, nights: list[date]) -> None:
    """Frees only the nights owned by `booking_id` inside an active Firestore transaction."""
    refs, existing = read_months_tx(transaction, db, room_id, nights)
    for month_doc_id, ref in refs.items():
        days = existing[month_doc_id]
        owned = {k: firestore.DELETE_FIELD for k, entry in days.items() if entry.get("bookingId") == booking_id}
        if owned:
            transaction.set(ref, {"days": owned}, merge=True)


def fetch_taken_days(db, nights: list[date]) -> dict[str, dict]:
    """Fetches availability day maps for every month spanned by `nights`."""
    months = sorted({f"{night:%Y-%m}" for night in nights})
    found = db.collection(Collection.AVAILABILITY).where(filter=FieldFilter("month", "in", months)).stream()
    return {snap.id: (snap.to_dict() or {}).get("days", {}) for snap in found}
