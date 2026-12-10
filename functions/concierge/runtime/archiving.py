"""Automatic post-checkout conversation archiving and shared archive field payloads."""

import traceback
from datetime import date, timedelta

from firebase_admin import firestore

from concierge.constants import ARCHIVE_AFTER_CHECKOUT_DAYS, HANDED_BACK, LIVE_BOOKING_STATUSES
from core.enums import ArchiveReason, Collection
from repositories import bookings_repo
from utils.datetime_utils import hotel_today


def archived_fields(reason: ArchiveReason | str) -> dict:
    """Conversation update payload marking a thread archived and clearing any open escalation."""
    return {
        "archived": True,
        "archivedAt": firestore.SERVER_TIMESTAMP,
        "archivedReason": str(reason),
        **HANDED_BACK,
    }


def _has_newer_live_booking(db, uid: str, checkout_iso: str) -> bool:
    for _, data in bookings_repo.list_guest_bookings(db, uid):
        if data.get("status") in LIVE_BOOKING_STATUSES and str(data.get("checkOut") or "") > checkout_iso:
            return True
    return False


def archive_checked_out_conversations(db, on_date: date | None = None) -> dict[str, int]:
    """Archives conversations whose confirmed stay checked out `ARCHIVE_AFTER_CHECKOUT_DAYS` ago.

    Skips conversations that are already archived, currently escalated for a staff reply,
    or belong to a guest who already holds a newer active/upcoming booking.
    """
    target = on_date or hotel_today()
    checkout_iso = f"{target - timedelta(days=ARCHIVE_AFTER_CHECKOUT_DAYS):%Y-%m-%d}"
    bookings = bookings_repo.list_confirmed_checkouts_on(db, checkout_iso)

    candidates: dict[str, str] = {}
    for booking in bookings:
        conversation_id = (booking.get("conversationId") or "").strip()
        uid = (booking.get("uid") or "").strip()
        if conversation_id and uid and conversation_id not in candidates:
            candidates[conversation_id] = uid

    counts = {"checked": len(candidates), "archived": 0, "skipped": 0, "failed": 0}

    for conversation_id, uid in candidates.items():
        try:
            ref = db.collection(Collection.CONVERSATIONS).document(conversation_id)
            snap = ref.get()
            if not snap.exists:
                counts["skipped"] += 1
                continue
            data = snap.to_dict() or {}
            if data.get("archived") is True or data.get("needsAdmin") is True:
                counts["skipped"] += 1
                continue
            if _has_newer_live_booking(db, uid, checkout_iso):
                counts["skipped"] += 1
                continue
            ref.update(archived_fields(ArchiveReason.AUTO_CHECKOUT))
            counts["archived"] += 1
        except Exception:
            counts["failed"] += 1
            print(f"archive_checked_out_conversations failed for conversation {conversation_id}")
            traceback.print_exc()

    return counts
