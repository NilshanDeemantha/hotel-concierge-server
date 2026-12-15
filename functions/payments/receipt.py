"""Booking confirmation email with Stripe's receipt PDF, sent once when a payment confirms the booking."""

import traceback
import urllib.request

import stripe

from bookings.messages import party_text
from concierge.prompts.knowledge import HOTEL
from core.config import HOTEL_NAME
from core.enums import HotelTopic, meal_plan_label
from mail import sender
from payments import config, policy
from utils.datetime_utils import format_long_date
from utils.formatting import format_lkr

CONTACT = HOTEL[HotelTopic.CONTACT_AND_TIMES]
RECEIPT_TIMEOUT_SECONDS = 10


def email_text(booking: dict, has_receipt: bool) -> str:
    board = meal_plan_label(booking.get("mealPlan"))
    party = party_text(booking)
    details = [
        f"Booking reference: {booking['reference']}",
        f"Room: {booking['roomName'] or booking['roomType']} ({booking['roomType']}), room {booking['roomNumber']}",
        board and f"Board: {board}",
        party and f"Guests: {party}",
        f"Check-in: {format_long_date(booking['checkIn'])}, from {booking['checkInTime']}",
        f"Check-out: {format_long_date(booking['checkOut'])}, by {booking['checkOutTime']}",
        f"Total paid: {format_lkr(booking['totalLKR'])}",
    ]
    receipt_line = "Your receipt is attached. " if has_receipt else ""
    return "\n\n".join([
        f"Dear {booking['guestName']},",
        "Thank you, we have received your payment and your booking is confirmed.",
        "\n".join(filter(None, details)),
        f"{receipt_line}If you need anything before you arrive, message Xenia, our concierge, in the chat.",
        policy.POLICY,
        f"We look forward to welcoming you.\n{HOTEL_NAME}\n{CONTACT['address']}\n{CONTACT['phone']}",
    ]) + "\n"


def receipt_pdf(session: dict) -> bytes | None:
    """Stripe's receipt PDF of the payment, or None: a missing receipt must not stop the confirmation."""
    if not session.get("invoice"):
        return None  # Paid through a link made before invoices were turned on: only invoiced payments have a receipt PDF.
    try:
        intent = stripe.PaymentIntent.retrieve(
            session["payment_intent"], expand=["latest_charge"], api_key=config.STRIPE_SECRET_KEY.value,
        )
        path, _, query = intent.latest_charge.receipt_url.partition("?")
        # shortcut: Stripe doesn't document the receipt PDF link, if it stops working emails go out without it: attach the Invoice's invoice_pdf then.
        with urllib.request.urlopen(f"{path}/pdf?{query}", timeout=RECEIPT_TIMEOUT_SECONDS) as response:
            pdf = response.read()
        if not pdf.startswith(b"%PDF"):
            raise ValueError("the receipt link did not return a PDF")
        return pdf
    except Exception:
        print(f"receipt for payment {session.get('payment_intent')} could not be downloaded: email sent without it")
        traceback.print_exc()
        return None


def send(booking: dict, session: dict) -> None:
    """Emails the confirmation and receipt. Failures are logged, never raised: the payment is already confirmed."""
    email = (session.get("customer_details") or {}).get("email")
    if not email:
        print(f"booking {booking['bookingId']} has no email: confirmation email skipped")
        return

    try:
        pdf = receipt_pdf(session)
        sender.send(
            email,
            f"Booking confirmed: {booking['reference']}, {HOTEL_NAME}",
            email_text(booking, pdf is not None),
            [(f"Receipt-{booking['reference']}.pdf", pdf)] if pdf else [],
        )
    except Exception:
        print(f"confirmation email failed for booking {booking['bookingId']}")
        traceback.print_exc()
