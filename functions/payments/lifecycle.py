"""Payment lifecycle orchestration: confirming payments, late refunds, unpaid cancels, and expiry sweeps."""

import stripe
from firebase_admin import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from core.enums import BookingStatus, CancelReason, Collection, PaymentRecordStatus
from payments import checkout, config, notices, receipt, transactions


def _refund_late_payment(db, booking_ref, booking: dict, session: dict) -> None:
    refund = stripe.Refund.create(
        payment_intent=session.get("payment_intent"),
        api_key=config.STRIPE_SECRET_KEY.value,
        idempotency_key=f"refund-{booking_ref.id}",
    )
    booking_ref.update({"refundedAt": firestore.SERVER_TIMESTAMP, "paymentIntentId": session.get("payment_intent")})
    db.collection(Collection.PAYMENTS).document(booking_ref.id).set({
        "status": PaymentRecordStatus.REFUNDED,
        "refundedAt": firestore.SERVER_TIMESTAMP,
        "paymentIntentId": session.get("payment_intent"),
        "refundId": refund.id,
        "amountPaidMinor": session.get("amount_total"),
    }, merge=True)
    notices.refunded(booking)


def mark_paid(db, session: dict, event_id: str | None = None) -> str:
    """Confirms a paid booking, refunds payments arriving after cancellation, or flags mismatches."""
    booking_ref = db.collection(Collection.BOOKINGS).document(session.get("client_reference_id") or "none")
    outcome, booking = firestore.transactional(transactions.mark_paid_tx)(
        db.transaction(), db, booking_ref, session, event_id
    )

    if outcome == "confirmed_now":
        receipt.send(booking, session)  # First: it never raises, so a failing chat notice cannot lose the email.
        notices.paid(booking)
    elif outcome == BookingStatus.CANCELLED and not booking.get("refundedAt") and not booking.get("paidAt"):
        _refund_late_payment(db, booking_ref, booking, session)
        outcome = PaymentRecordStatus.REFUNDED
    elif outcome == PaymentRecordStatus.MISMATCH:
        print(f"payment mismatch for booking {booking_ref.id}: not confirmed")
        booking_ref.update({"paymentIssue": "The paid amount or session did not match the booking."})
        db.collection(Collection.PAYMENTS).document(booking_ref.id).set(
            {"status": PaymentRecordStatus.MISMATCH},
            merge=True,
        )

    return outcome


def cancel_unpaid(db, booking_id: str, reason: str) -> bool:
    """Cancels a `payment_pending` booking, releases its nights, and notifies the guest."""
    booking = transactions.cancel(db, booking_id, reason)
    if booking is None:
        return False
    notices.cancelled(booking, reason)
    return True


def expire_overdue(db, now) -> dict[str, int]:
    """Scheduled sweep that cancels unpaid bookings past their deadline (confirming last-second payments)."""
    done = {"cancelled": 0, "paid": 0}
    pending_docs = (
        db.collection(Collection.BOOKINGS)
        .where(filter=FieldFilter("status", "==", BookingStatus.PAYMENT_PENDING))
        .stream()
    )

    for doc_snap in pending_docs:
        booking = doc_snap.to_dict() or {}
        if booking.get("paymentDeadline") is None or booking["paymentDeadline"] > now:
            continue

        session_id = booking.get("checkoutSessionId")
        if session_id:
            try:
                checkout.expire_session(session_id)
            except stripe.InvalidRequestError:
                session = stripe.checkout.Session.retrieve(session_id, api_key=config.STRIPE_SECRET_KEY.value)
                if session.payment_status == "paid":
                    mark_paid(db, session.to_dict())
                    done["paid"] += 1
                    continue

        if cancel_unpaid(db, doc_snap.id, CancelReason.PAYMENT_NOT_RECEIVED):
            done["cancelled"] += 1

    return done
