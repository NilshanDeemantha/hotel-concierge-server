"""Verified Stripe webhook endpoint and scheduled unpaid-booking expiry sweep."""

import traceback

import stripe
from firebase_admin import firestore
from firebase_functions import https_fn, options, scheduler_fn

from core.enums import CancelReason, Collection, StripeEventType
from core.http import check_post_request, json_response
from mail import config as mail_config
from payments import config, lifecycle
from payments.constants import (
    EXPIRE_SCHEDULE,
    FAILED_WEBHOOK_EVENTS,
    PAID_WEBHOOK_EVENTS,
    WEBHOOK_MAX_BODY_BYTES,
)
from utils.datetime_utils import utc_now


def handle_event(db, event: dict) -> str:
    """Processes one verified Stripe event idempotently by event ID and returns the outcome."""
    event_ref = db.collection(Collection.STRIPE_EVENTS).document(event["id"])
    if event_ref.get().exists:
        return "duplicate"

    session = event["data"]["object"]
    booking_id = session.get("client_reference_id")
    kind = event["type"]

    if not booking_id:
        outcome = "ignored"
    elif kind in PAID_WEBHOOK_EVENTS:
        outcome = lifecycle.mark_paid(db, session, event["id"]) if session.get("payment_status") == "paid" else "waiting"
    elif kind in FAILED_WEBHOOK_EVENTS:
        reason = (
            CancelReason.PAYMENT_LINK_EXPIRED
            if kind == StripeEventType.CHECKOUT_EXPIRED
            else CancelReason.PAYMENT_FAILED
        )
        outcome = "cancelled" if lifecycle.cancel_unpaid(db, booking_id, reason) else "nothing_to_cancel"
    else:
        outcome = "ignored"

    event_ref.set({
        "type": kind,
        "outcome": outcome,
        "bookingId": booking_id,
        "processedAt": firestore.SERVER_TIMESTAMP,
    })
    return outcome


@https_fn.on_request(secrets=[config.STRIPE_SECRET_KEY, config.STRIPE_WEBHOOK_SECRET, *mail_config.SECRETS])
def stripe_webhook(req: https_fn.Request) -> https_fn.Response:
    """Verifies Stripe signature on the raw request body and processes payment lifecycle events."""
    rejected = check_post_request(req, WEBHOOK_MAX_BODY_BYTES)
    if rejected is not None:
        return rejected

    try:
        event = stripe.Webhook.construct_event(
            req.get_data(),
            req.headers.get("Stripe-Signature", ""),
            config.STRIPE_WEBHOOK_SECRET.value,
        ).to_dict()
    except (ValueError, stripe.SignatureVerificationError):
        return json_response({"error": "Invalid signature"}, 400)

    # Test-mode events must never touch a live setup and vice versa.
    if bool(event.get("livemode")) != config.is_live_key(config.STRIPE_SECRET_KEY.value):
        return json_response({"received": True, "ignored": "mode"}, 200)

    try:
        outcome = handle_event(firestore.client(), event)
    except Exception:
        print(f"stripe_webhook failed for event {event.get('id')}")
        traceback.print_exc()
        return json_response({"error": "Could not process the event"}, 500)

    return json_response({"received": True, "outcome": outcome}, 200)


@scheduler_fn.on_schedule(
    schedule=EXPIRE_SCHEDULE,
    secrets=[config.STRIPE_SECRET_KEY, *mail_config.SECRETS],
    retry_count=0,
    memory=options.MemoryOption.MB_256,
)
def expire_unpaid_bookings(event: scheduler_fn.ScheduledEvent) -> None:
    """Cancels bookings past their payment deadline and frees their rooms."""
    done = lifecycle.expire_overdue(firestore.client(), utc_now())
    print(f"expire_unpaid_bookings: {done}")
