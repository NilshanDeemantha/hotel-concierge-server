"""Deterministic templated check-out morning Google review invitation messages and attachments."""

from core.config import DEFAULT_CHECK_OUT_TIME, GOOGLE_REVIEW_URL, MAX_MESSAGE_CHARS
from core.enums import ReviewMessageStatus, meal_plan_label
from utils.datetime_utils import format_long_date
from utils.formatting import pluralize


def checkout_review_doc_id(booking_id: str) -> str:
    """Deterministic message ID so each booking receives at most one check-out review invite."""
    return f"{booking_id}-checkout-review"


def _first_name(guest_name: str) -> str:
    parts = (guest_name or "").strip().split()
    return parts[0] if parts else ""


def _room_summary(booking: dict) -> str:
    room_name = (booking.get("roomName") or "").strip()
    room_type = (booking.get("roomType") or "").strip()
    room_number = str(booking.get("roomNumber") or "").strip()
    label = room_name or room_type or "your room"
    extras = [
        part
        for part in (
            room_type if room_type and room_type != label else "",
            f"Room {room_number}" if room_number else "",
        )
        if part
    ]
    return f"{label} ({', '.join(extras)})" if extras else label


def build_checkout_review_text(booking: dict) -> str:
    """Builds the deterministic 9:00 AM check-out day templated chat message inviting a Google review."""
    first = _first_name(booking.get("guestName", ""))
    greeting = f"Good morning, {first}!" if first else "Good morning!"
    room = _room_summary(booking)
    reference = (booking.get("reference") or "").strip()
    ref_part = f" (booking {reference})" if reference else ""

    check_in = format_long_date(booking["checkIn"]) if booking.get("checkIn") else ""
    check_out = format_long_date(booking["checkOut"]) if booking.get("checkOut") else ""
    nights = booking.get("nights")
    board = meal_plan_label(booking.get("mealPlan"))
    check_out_time = booking.get("checkOutTime") or DEFAULT_CHECK_OUT_TIME

    stay_bits: list[str] = []
    if check_in and check_out:
        nights_part = f" ({nights} {pluralize(nights, 'night')})" if nights else ""
        stay_bits.append(f"{check_in} to {check_out}{nights_part}")
    if board:
        stay_bits.append(board)
    stay_details = f" — {', '.join(stay_bits)}" if stay_bits else ""

    text = (
        f"{greeting} Thank you for staying with us at Thambili Bay Hotel in {room}{ref_part}{stay_details}. "
        f"As a gentle reminder, check-out is by {check_out_time} today. "
        "Before you head off, we would love to hear how your stay was! "
        "Tap \"Add Google Review\" below to rate your room, food, location, value for money, and service — "
        "we will put your selections together so you can post it directly as a public Google review for Thambili Bay Hotel."
    )
    return text[:MAX_MESSAGE_CHARS]


def build_checkout_review_attachment(booking: dict) -> dict:
    """Builds the structured `review` chat attachment metadata rendered by the web ReviewCard."""
    return {
        "bookingId": booking.get("bookingId") or "",
        "reference": (booking.get("reference") or "").strip(),
        "roomName": (booking.get("roomName") or "").strip(),
        "roomType": (booking.get("roomType") or "").strip(),
        "roomNumber": str(booking.get("roomNumber") or "").strip(),
        "mealPlan": meal_plan_label(booking.get("mealPlan")),
        "checkIn": (booking.get("checkIn") or "").strip(),
        "checkOut": (booking.get("checkOut") or "").strip(),
        "nights": int(booking.get("nights") or 0),
        "googleReviewUrl": GOOGLE_REVIEW_URL,
        "status": ReviewMessageStatus.PENDING.value,
    }
