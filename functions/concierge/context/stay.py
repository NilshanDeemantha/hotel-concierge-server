"""Live summary of a guest's current and upcoming bookings injected into Xenia's system prompt."""

from datetime import datetime

from firebase_admin import firestore

from bookings.constants import MAX_UPCOMING_PER_GUEST
from bookings.messages import party_text
from concierge.constants import LIVE_BOOKING_STATUSES
from core.enums import BookingStatus, meal_plan_label
from repositories import bookings_repo
from utils.datetime_utils import hotel_now
from utils.formatting import format_lkr


def _format_booking_line(booking: dict, at: datetime) -> str:
    if bookings_repo.is_stay_active(booking, at):
        state = "the guest is staying now"
    elif booking["status"] == BookingStatus.CONFIRMED:
        state = "paid and confirmed"
    else:
        state = "reserved, waiting for payment"

    room_label = booking.get("roomName") or booking.get("roomType")
    party = party_text(booking) or "party not recorded"
    board = meal_plan_label(booking.get("mealPlan"))
    board_segment = f", {board}" if board else ""
    return (
        f"- {booking.get('reference')}: {room_label} (room {booking.get('roomNumber')}{board_segment}), "
        f"{booking.get('checkIn')} to {booking.get('checkOut')}, {booking.get('nights')} nights, "
        f"{party}, {format_lkr(booking.get('totalLKR', 0))}, {state}. "
        f"Check-in from {booking.get('checkInTime')}, check-out by {booking.get('checkOutTime')}."
    )


def context(uid: str, db=None, at: datetime | None = None) -> str:
    """Returns current and upcoming bookings as prompt lines, or '' if the Firestore read fails."""
    current_time = at or hotel_now()
    try:
        client = db or firestore.client()
        found = [data for _, data in bookings_repo.list_guest_bookings(client, uid)]
    except Exception:
        print("stay.context: could not read the bookings")
        return ""

    today_iso = f"{current_time:%Y-%m-%d}"
    live = sorted(
        (b for b in found if b.get("status") in LIVE_BOOKING_STATUSES and b.get("checkOut", "") >= today_iso),
        key=lambda b: b.get("checkIn", ""),
    )
    if not live:
        return (
            "The guest has no current or upcoming bookings (real data, always right). "
            "If they say they have one, it is not on their account: they can book with you now."
        )
    header = "The guest's own bookings (real data, always right: use it for their room, dates and status, even when the chat says otherwise):\n"
    return header + "\n".join(_format_booking_line(booking, current_time) for booking in live[:MAX_UPCOMING_PER_GUEST])
