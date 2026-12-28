"""Live summary of a guest's current and upcoming bookings injected into Xenia's system prompt."""

from datetime import datetime

from firebase_admin import firestore

from bookings.constants import MAX_UPCOMING_PER_GUEST
from bookings.messages import party_text
from concierge.constants import LIVE_BOOKING_STATUSES
from core.enums import BookingStatus, meal_plan_label
from dining import service as dining_service
from repositories import bookings_repo
from utils.datetime_utils import format_hotel_clock, format_hotel_clock_and_date, hotel_now
from utils.formatting import format_lkr


def _format_booking_line(booking: dict, at: datetime) -> str:
    if booking.get("status") == BookingStatus.CHECKED_IN:
        state = "checked in — the guest is staying now"
    elif bookings_repo.is_stay_active(booking, at):
        state = "the guest is staying now"
    elif booking["status"] == BookingStatus.CONFIRMED:
        state = "paid and confirmed"
    else:
        state = "reserved, waiting for payment"

    room_label = booking.get("roomName") or booking.get("roomType")
    party = party_text(booking) or "party not recorded"
    board = meal_plan_label(booking.get("mealPlan"))
    board_segment = f", {board}" if board else ""
    requests = booking.get("roomRequests")
    requests_segment = f" Saved room requests: {', '.join(requests)}." if requests else ""
    return (
        f"- {booking.get('reference')}: {room_label} (room {booking.get('roomNumber')}{board_segment}), "
        f"{booking.get('checkIn')} to {booking.get('checkOut')}, {booking.get('nights')} nights, "
        f"{party}, {format_lkr(booking.get('totalLKR', 0))}, {state}. "
        f"Check-in from {booking.get('checkInTime')}, check-out by {booking.get('checkOutTime')}."
        f"{requests_segment}"
    )


def _format_dining_line(req: dict) -> str:
    dishes = ", ".join(item.get("name", "") for item in req.get("items") or [] if item.get("name"))
    requested_for = req.get("requestedFor")
    prep_start_at = req.get("prepStartAt")
    timing = ""
    if isinstance(requested_for, datetime):
        timing += f", for {format_hotel_clock_and_date(requested_for)}"
    if isinstance(prep_start_at, datetime):
        timing += f", change/cancel cutoff {format_hotel_clock(prep_start_at)}"
    return (
        f"- {req.get('reference')}: {req.get('meal')} ({dishes}), "
        f"service: {req.get('service')}{timing}, status: {req.get('status')}."
    )


def _dining_context_block(client, uid: str) -> str:
    try:
        active_orders = [data for _, data in dining_service.list_guest_active_requests(client, uid)]
    except Exception:
        return ""
    if not active_orders:
        return ""
    lines = "\n".join(_format_dining_line(req) for req in active_orders)
    return f"\nThe guest's active dining requests (use these exact references for changes or cancellations):\n{lines}"


def context(uid: str, db=None, at: datetime | None = None) -> str:
    """Returns current and upcoming bookings (and active dining requests) as prompt lines, or '' if reads fail."""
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
    bookings_text = header + "\n".join(_format_booking_line(booking, current_time) for booking in live[:MAX_UPCOMING_PER_GUEST])
    return bookings_text + _dining_context_block(client, uid)
