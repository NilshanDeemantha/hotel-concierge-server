"""Stripe Checkout Session creation, retrieval, and expiration."""

from datetime import datetime, timezone

import stripe
from firebase_admin import auth, firestore

from core.enums import BookingStatus, Collection, PaymentRecordStatus, meal_plan_label
from core.errors import PaymentError
from payments import config
from utils.datetime_utils import utc_now


def _guest_email(uid: str) -> str | None:
    try:
        return auth.get_user(uid).email
    except Exception:
        return None  # Receipt email is optional.


def _now() -> datetime:
    """Current UTC timestamp (patchable seam for deterministic tests)."""
    return utc_now()


def _deadline(booking: dict) -> datetime:
    return booking["paymentDeadline"].astimezone(timezone.utc)


def create_session(db, booking: dict) -> dict:
    """Creates an idempotent one-time Stripe Checkout Session priced strictly from the server booking."""
    booking_id = booking["bookingId"]
    deadline = _deadline(booking)
    email = _guest_email(booking["uid"])
    room_label = booking["roomName"] or booking["roomType"]
    board = meal_plan_label(booking.get("mealPlan"))
    board_prefix = f"{board} · " if board else ""

    session = stripe.checkout.Session.create(
        mode="payment",
        submit_type="pay",
        client_reference_id=booking_id,
        **({"customer_email": email} if email else {}),
        line_items=[{
            "quantity": 1,
            "price_data": {
                "currency": config.CURRENCY,
                "unit_amount": config.minor_units(booking["totalLKR"]),
                "product_data": {
                    "name": f"{room_label} ({booking['roomType']}), room {booking['roomNumber']}",
                    "description": (
                        f"{board_prefix}{booking['checkIn']} to {booking['checkOut']}, "
                        f"{booking['nights']} night(s). Booking {booking['reference']}"
                    ),
                },
            },
        }],
        metadata={"booking_id": booking_id, "reference": booking["reference"]},
        invoice_creation={"enabled": True},  # Only invoiced payments have a receipt PDF, which goes in the confirmation email.
        payment_intent_data={
            "description": f"Thambili Bay booking {booking['reference']}",
            "metadata": {"booking_id": booking_id, "reference": booking["reference"]},
        },
        expires_at=int(max(deadline, _now() + config.STRIPE_MIN_LIFETIME).timestamp()),
        success_url=f"{config.SITE_URL}/payment/success?ref={booking['reference']}",
        cancel_url=f"{config.SITE_URL}/payment/cancelled?ref={booking['reference']}",
        api_key=config.STRIPE_SECRET_KEY.value,
        idempotency_key=f"checkout-{booking_id}",
    )

    db.collection(Collection.BOOKINGS).document(booking_id).update({"checkoutSessionId": session.id})
    db.collection(Collection.PAYMENTS).document(booking_id).set({
        "bookingId": booking_id,
        "uid": booking["uid"],
        "reference": booking["reference"],
        "checkoutSessionId": session.id,
        "amountLKR": booking["totalLKR"],
        "amountMinor": config.minor_units(booking["totalLKR"]),
        "currency": config.CURRENCY,
        "status": PaymentRecordStatus.PENDING,
        "expiresAt": deadline,
        "createdAt": firestore.SERVER_TIMESTAMP,
    }, merge=True)

    return {"url": session.url, "expiresAt": deadline.isoformat(), "sessionId": session.id}


def link_for(db, booking: dict) -> dict:
    """Returns an existing open Checkout URL or creates one for a `payment_pending` booking."""
    if booking.get("status") != BookingStatus.PAYMENT_PENDING:
        raise PaymentError("This booking is not waiting for payment.")
    if _deadline(booking) <= _now():
        raise PaymentError("The time to pay for this booking has run out, so it is being cancelled.")

    session_id = booking.get("checkoutSessionId")
    if not session_id:
        return create_session(db, booking)

    session = stripe.checkout.Session.retrieve(session_id, api_key=config.STRIPE_SECRET_KEY.value)
    if session.status != "open" or not (session.url or "").startswith(config.CHECKOUT_HOST):
        raise PaymentError("The payment link is no longer open.")
    return {"url": session.url, "expiresAt": _deadline(booking).isoformat(), "sessionId": session.id}


def expire_session(session_id: str) -> None:
    """Expires an open Stripe Checkout Session so its link can no longer be paid."""
    stripe.checkout.Session.expire(session_id, api_key=config.STRIPE_SECRET_KEY.value)
