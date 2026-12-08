"""Deterministic guest-facing confirmation text for bookings."""

from utils.datetime_utils import format_hotel_time, format_long_date
from utils.formatting import format_lkr, pluralize


def confirmation_text(booking: dict) -> str:
    """Formats the exact server-written booking reservation summary sent after booking."""
    check_in = format_long_date(booking["checkIn"])
    check_out = format_long_date(booking["checkOut"])
    nights_word = pluralize(booking["nights"], "night")
    room_label = booking["roomName"] or booking["roomType"]

    return (
        f"Your room is reserved, and will be confirmed when you pay. Reference {booking['reference']}: {room_label} "
        f"({booking['roomType']}, room {booking['roomNumber']}) for {booking['nights']} {nights_word}, "
        f"{check_in} to {check_out}, {format_lkr(booking['totalLKR'])} in total "
        f"({format_lkr(booking['pricePerNightLKR'])} per night). "
        f"Check-in is from {booking['checkInTime']} on {check_in} and check-out is by {booking['checkOutTime']} "
        f"on {check_out}. The room is held until {format_hotel_time(booking['paymentDeadline'])}: pay with the "
        "payment link in my next message before then, or the booking is cancelled automatically. "
        "Please keep your reference."
    )
