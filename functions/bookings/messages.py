"""Deterministic guest-facing confirmation text and party formatting for bookings."""

from core.enums import meal_plan_label
from utils.datetime_utils import format_hotel_time, format_long_date
from utils.formatting import format_lkr, pluralize


def party_text(booking: dict) -> str:
    """Formats party size like '2 adults and 1 child', or '' for older bookings without party counts."""
    adults = booking.get("adults")
    children = booking.get("children") or 0
    if not adults:
        return ""
    text = f"{adults} {pluralize(adults, 'adult')}"
    return text + (f" and {children} {pluralize(children, 'child', 'children')}" if children else "")


def confirmation_text(booking: dict) -> str:
    """Formats the exact server-written booking reservation summary sent after booking."""
    check_in = format_long_date(booking["checkIn"])
    check_out = format_long_date(booking["checkOut"])
    nights_word = pluralize(booking["nights"], "night")
    room_label = booking["roomName"] or booking["roomType"]
    party = party_text(booking)
    party_prefix = f"{party} for " if party else ""
    board = meal_plan_label(booking.get("mealPlan"))
    board_segment = f", {board}" if board else ""

    return (
        f"Your room is reserved, and will be confirmed when you pay. Reference {booking['reference']}: {room_label} "
        f"({booking['roomType']}, room {booking['roomNumber']}{board_segment}) for {party_prefix}{booking['nights']} {nights_word}, "
        f"{check_in} to {check_out}, {format_lkr(booking['totalLKR'])} in total "
        f"({format_lkr(booking['pricePerNightLKR'])} per night). "
        f"Check-in is from {booking['checkInTime']} on {check_in} and check-out is by {booking['checkOutTime']} "
        f"on {check_out}. The room is held until {format_hotel_time(booking['paymentDeadline'])}: pay with the "
        "payment link in my next message before then, or the booking is cancelled automatically. "
        "Please keep your reference."
    )
