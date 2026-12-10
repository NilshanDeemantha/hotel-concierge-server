"""Deterministic guest chat notices for payment links, receipts, cancellations, and refunds."""

import traceback

from google.api_core.exceptions import AlreadyExists

from concierge.runtime import chat
from core.enums import BookingStatus, CancelReason, PaymentMessageStatus
from core.errors import PaymentError
from payments import checkout, config, policy
from utils.formatting import format_lkr
from whatsapp import guests as whatsapp_guests


def _send_idempotent(booking: dict, doc_id: str, text: str, **extra) -> None:
    try:
        chat.save_notice(booking["conversationId"], booking["uid"], doc_id, text, **extra)
    except AlreadyExists:
        pass  # Repeated webhook or task delivery: guest already received this notice.


def payment_text(booking: dict, link: dict) -> str:
    return (
        f"To keep your booking {booking['reference']} active, please pay {format_lkr(booking['totalLKR'])} with the secure "
        f"one-time payment link below. The link expires at {config.format_time(booking['paymentDeadline'])}. "
        "If the payment is not received by then, the booking is cancelled automatically and the room is released. "
        + policy.POLICY
    )


def send_payment_link(db, booking: dict, doc_id: str) -> None:
    """Sends the Stripe Checkout link message (rendered as a Pay now button in chat)."""
    try:
        link = checkout.link_for(db, booking)
    except PaymentError as err:
        _send_idempotent(booking, doc_id, f"I could not send the payment link for booking {booking['reference']}: {err.message}")
        return
    except Exception:
        print("payment link failed")
        traceback.print_exc()
        _send_idempotent(
            booking,
            doc_id,
            f"I could not create the payment link for booking {booking['reference']} just now. "
            "Ask me to send it again, and pay before the booking expires.",
        )
        return

    _send_idempotent(
        booking,
        doc_id,
        payment_text(booking, link),
        payment={"url": link["url"], "expiresAt": link["expiresAt"]},
        paymentBookingId=booking["bookingId"],
    )


def paid(booking: dict) -> None:
    chat.set_payment_status(booking["bookingId"], PaymentMessageStatus.PAID)
    room_label = booking["roomName"] or booking["roomType"]
    _send_idempotent(
        booking,
        f"{booking['bookingId']}-paid",
        f"Payment received, thank you. Your booking {booking['reference']} is now confirmed: "
        f"{room_label}, {booking['checkIn']} to {booking['checkOut']}.",
    )
    whatsapp_guests.close_after_payment(booking)


def cancelled(booking: dict, reason: str = CancelReason.PAYMENT_NOT_RECEIVED) -> None:
    chat.set_payment_status(booking["bookingId"], PaymentMessageStatus.CLOSED)
    why = (
        "as you asked. Nothing was charged"
        if reason == CancelReason.GUEST_REQUEST
        else "because the payment was not received in time"
    )
    _send_idempotent(
        booking,
        f"{booking['bookingId']}-cancelled",
        f"Your booking {booking['reference']} was cancelled {why}, and the room "
        "has been released. If you would still like to stay, ask me to check availability and book again.",
    )


def guest_cancelled(booking: dict, quote: dict) -> None:
    """Sends refund policy breakdown after a guest-initiated cancellation."""
    if quote["status"] == BookingStatus.PAYMENT_PENDING:
        return cancelled(booking, CancelReason.GUEST_REQUEST)

    if quote.get("refunded"):
        refund_detail = (
            f"{format_lkr(quote['refundLKR'])} of the {format_lkr(quote['totalLKR'])} you paid is being refunded "
            "to your card, usually within 5 to 10 business days."
        )
    else:
        refund_detail = (
            f"The refund of {format_lkr(quote['refundLKR'])} could not be sent automatically just now. Reception has been "
            "alerted and will send it to your card: please quote your booking reference if you do not hear from us."
        )

    _send_idempotent(
        booking,
        f"{booking['bookingId']}-guest-cancelled",
        f"Your booking {booking['reference']} is cancelled and the room has been released. You cancelled "
        f"{quote['daysBeforeCheckIn']} days before check-in, so {quote['deductPercent']}% is deducted under our refund policy. "
        f"{refund_detail}",
    )


def refunded(booking: dict) -> None:
    _send_idempotent(
        booking,
        f"{booking['bookingId']}-refunded",
        f"Your payment for booking {booking['reference']} arrived after the booking had been cancelled, so it has been "
        "refunded in full. It can take a few days to show on your card. Ask me to check availability to book again.",
    )
