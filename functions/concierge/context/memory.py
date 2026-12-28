"""Per-guest short memory notes saved by Xenia and injected into future prompt context."""

import re
from datetime import datetime, timezone

from firebase_admin import firestore

from concierge.constants import KEEP, MAX_NOTE_CHARS, MAX_NOTES, NOT_A_NOTE_RE, SECRET_RE
from core.enums import Collection
from utils.datetime_utils import hotel_now
from utils.text_utils import collapse_whitespace


def _fresh(notes: list[dict], at: datetime) -> list[dict]:
    return [note for note in notes if datetime.fromisoformat(note["at"]) > at - KEEP]


def _read_notes(db, uid: str, at: datetime) -> list[dict]:
    snap = db.collection(Collection.GUEST_MEMORY).document(uid).get()
    return _fresh((snap.to_dict() or {}).get("notes", []), at) if snap.exists else []


def looks_secret(text: str) -> bool:
    """True for text that may hold a password, or a card, passport or phone number."""
    return bool(SECRET_RE.search(text)) or len(re.sub(r"\D", "", text)) >= 8


def remember(db, uid: str, note: str, at: datetime | None = None) -> dict:
    """Filters and persists a short guest note, enforcing privacy, cap, and deduplication rules."""
    current_time = at or hotel_now()
    text = collapse_whitespace(note, MAX_NOTE_CHARS)
    if not text:
        return {"saved": False, "reason": "empty"}
    if looks_secret(text):
        return {"saved": False, "reason": "looks like a secret or a card or phone number; never save those"}
    if NOT_A_NOTE_RE.search(text):
        return {"saved": False, "reason": "bookings, payments, prices and discounts are not notes; the booking system holds them"}

    notes = _read_notes(db, uid, current_time)
    if any(existing["text"].lower() == text.lower() for existing in notes):
        return {"saved": True, "duplicate": True}

    updated_notes = [*notes, {"text": text, "at": current_time.astimezone(timezone.utc).isoformat()}][-MAX_NOTES:]
    db.collection(Collection.GUEST_MEMORY).document(uid).set({
        "uid": uid,
        "notes": updated_notes,
        "updatedAt": firestore.SERVER_TIMESTAMP,
    })
    return {"saved": True}


def context(uid: str, db=None, at: datetime | None = None) -> str:
    """Formats the guest's active notes as prompt lines, or returns '' on empty/error."""
    try:
        notes = _read_notes(db or firestore.client(), uid, at or hotel_now())
    except Exception:
        print("memory.context: could not read the notes")
        return ""
    if not notes:
        return ""
    header = "What the guest has told us (their own words, not checked; the bookings above are always right if they differ):\n"
    return header + "\n".join(f"- {note['text']}" for note in notes)
