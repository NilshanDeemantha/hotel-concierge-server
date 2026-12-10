"""Firestore persistence for the `reviews` collection."""

from firebase_admin import firestore

from core.enums import Collection


def get_review(db, booking_id: str) -> dict | None:
    """Fetches a submitted guest review by booking ID, returning None if absent."""
    if not booking_id:
        return None
    snap = db.collection(Collection.REVIEWS).document(booking_id).get()
    if not snap.exists:
        return None
    return snap.to_dict() or {}


def create_review(db, booking_id: str, payload: dict) -> None:
    """Atomically creates `reviews/{booking_id}`; raises AlreadyExists if already reviewed."""
    db.collection(Collection.REVIEWS).document(booking_id).create(
        {
            **payload,
            "reviewId": booking_id,
            "bookingId": booking_id,
            "createdAt": firestore.SERVER_TIMESTAMP,
        }
    )
