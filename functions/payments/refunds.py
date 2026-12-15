"""Guest-initiated booking cancellations and Stripe policy refunds."""

import traceback

import stripe
from firebase_admin import firestore

from bookings import validation as booking_validation
from core.enums import BookingStatus, CancelReason, Collection, PaymentRecordStatus, RefundStatus
from core.errors import BookingError
from payments import checkout, config, lifecycle, policy, transactions


def quote_for(found: dict) -> dict:
    """Computes the cancellation outcome under the refund policy without mutating state."""
    status = found.get("status")
    if status == BookingStatus.PAYMENT_PENDING:
        return {"status": status, "refundLKR": 0, "note": "Nothing has been paid, so nothing is charged or refunded."}
    if status == BookingStatus.CHECKED_IN:
        raise BookingError("You have already checked in for this stay, so it cannot be cancelled here. Please speak with reception.")
    if status == BookingStatus.CHECKED_OUT:
        raise BookingError("This stay has already been completed, so it cannot be cancelled.")
    if status != BookingStatus.CONFIRMED:
        raise BookingError("This booking is not active, so there is nothing to cancel.")

    quote = policy.quote(found["checkIn"], found["totalLKR"], booking_validation.today())
    if quote["daysBeforeCheckIn"] < 0:
        raise BookingError("This stay has already started, so it cannot be cancelled here.")
    return {"status": status, "totalLKR": found["totalLKR"], **quote}


def _cancel_unpaid_booking(db, found: dict) -> None:
    session_id = found.get("checkoutSessionId")
    if session_id:
        try:
            checkout.expire_session(session_id)
        except stripe.InvalidRequestError:
            pass  # Already closed or paid; the transaction below re-checks status.
    if not lifecycle.cancel_unpaid(db, found["bookingId"], CancelReason.GUEST_REQUEST):
        raise BookingError("This booking is no longer waiting for payment.")


def cancel(db, found: dict) -> dict:
    """Cancels a guest booking, frees its nights, and issues any eligible Stripe refund."""
    quote = quote_for(found)
    booking_id = found["bookingId"]

    if quote["status"] == BookingStatus.PAYMENT_PENDING:
        _cancel_unpaid_booking(db, found)
        return quote

    refund_fields = {
        "cancelReason": CancelReason.GUEST_REQUEST,
        "refundLKR": quote["refundLKR"],
        "refundPercent": quote["refundPercent"],
        "refundStatus": RefundStatus.PENDING,
    }
    if (
        transactions.cancel(
            db,
            booking_id,
            CancelReason.GUEST_REQUEST,
            allowed=(BookingStatus.CONFIRMED,),
            extra=refund_fields,
        )
        is None
    ):
        raise BookingError("This booking has already been cancelled.")

    booking_ref = db.collection(Collection.BOOKINGS).document(booking_id)
    pay_ref = db.collection(Collection.PAYMENTS).document(booking_id)
    try:
        refund = stripe.Refund.create(
            payment_intent=found["paymentIntentId"],
            amount=config.minor_units(quote["refundLKR"]),
            reason="requested_by_customer",
            metadata={"booking_id": booking_id},
            api_key=config.STRIPE_SECRET_KEY.value,
            idempotency_key=f"guest-refund-{booking_id}",
        )
        booking_ref.update({"refundStatus": RefundStatus.DONE, "refundId": refund.id})
        pay_ref.set({
            "status": (
                PaymentRecordStatus.REFUNDED
                if quote["refundPercent"] == 100
                else PaymentRecordStatus.PARTIALLY_REFUNDED
            ),
            "refundId": refund.id,
            "refundedAmountMinor": config.minor_units(quote["refundLKR"]),
            "refundedAt": firestore.SERVER_TIMESTAMP,
        }, merge=True)
        quote["refunded"] = True
    except Exception:
        # The cancellation still stands; flag for manual refund in Stripe.
        print(f"guest refund failed for booking {booking_id}")
        traceback.print_exc()
        booking_ref.update({"refundStatus": RefundStatus.FAILED})
        pay_ref.set({"status": PaymentRecordStatus.REFUND_FAILED}, merge=True)
        quote["refunded"] = False

    return quote
