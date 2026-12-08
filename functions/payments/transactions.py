"""Atomic Firestore transactions for booking payment confirmation and cancellation."""

from firebase_admin import firestore

from core.enums import BookingStatus, Collection, PaymentRecordStatus
from payments import config
from repositories import availability_repo


def mark_paid_tx(transaction, db, booking_ref, session: dict, event_id: str | None) -> tuple[str, dict]:
    """Transitions a `payment_pending` booking to `confirmed` after verifying session, amount, and currency."""
    snap = booking_ref.get(transaction=transaction)
    if not snap.exists:
        return "unknown", {}

    booking = snap.to_dict()
    if (
        booking.get("checkoutSessionId") not in (None, session["id"])
        or session.get("amount_total") != config.minor_units(booking["totalLKR"])
        or (session.get("currency") or "").lower() != config.CURRENCY
    ):
        return "mismatch", booking

    if booking["status"] == BookingStatus.PAYMENT_PENDING:
        transaction.update(booking_ref, {
            "status": BookingStatus.CONFIRMED,
            "paidAt": firestore.SERVER_TIMESTAMP,
            "paymentIntentId": session.get("payment_intent"),
            "checkoutSessionId": session["id"],
        })
        transaction.set(db.collection(Collection.PAYMENTS).document(booking_ref.id), {
            "status": PaymentRecordStatus.PAID,
            "paidAt": firestore.SERVER_TIMESTAMP,
            "paymentIntentId": session.get("payment_intent"),
            "checkoutSessionId": session["id"],
            "paymentStatus": session.get("payment_status"),
            "amountPaidMinor": session.get("amount_total"),
            "currency": session.get("currency"),
            "customerEmail": (session.get("customer_details") or {}).get("email"),
            "paymentMethodTypes": session.get("payment_method_types"),
            "stripeEventId": event_id,
        }, merge=True)
        return "confirmed_now", booking

    return booking["status"], booking


def cancel_booking_tx(
    transaction,
    db,
    booking_ref,
    reason: str,
    allowed: tuple[str, ...] = (BookingStatus.PAYMENT_PENDING,),
    extra: dict | None = None,
) -> dict | None:
    """Cancels a booking if its status is in `allowed` and releases only the nights it owns."""
    snap = booking_ref.get(transaction=transaction)
    if not snap.exists or snap.to_dict().get("status") not in allowed:
        return None

    booking = snap.to_dict()
    nights = availability_repo.parse_nights(booking["checkIn"], booking["checkOut"], error_factory=ValueError)
    availability_repo.release_booking_nights_tx(transaction, db, booking["roomId"], booking_ref.id, nights)

    transaction.set(
        db.collection(Collection.PAYMENTS).document(booking_ref.id),
        {"status": PaymentRecordStatus.EXPIRED},
        merge=True,
    )
    transaction.update(booking_ref, {
        "status": BookingStatus.CANCELLED,
        "cancelledAt": firestore.SERVER_TIMESTAMP,
        "cancelReason": reason,
        **(extra or {}),
    })
    return booking


def cancel(
    db,
    booking_id: str,
    reason: str,
    allowed: tuple[str, ...] = (BookingStatus.PAYMENT_PENDING,),
    extra: dict | None = None,
) -> dict | None:
    """Executes `cancel_booking_tx` inside a fresh Firestore transaction."""
    booking_ref = db.collection(Collection.BOOKINGS).document(booking_id)
    return firestore.transactional(cancel_booking_tx)(db.transaction(), db, booking_ref, reason, allowed, extra)
