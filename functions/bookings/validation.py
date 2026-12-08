"""Stay window validation rules for guest bookings."""

from datetime import date, timedelta

from bookings.constants import MAX_BOOKING_NIGHTS, MAX_DAYS_AHEAD
from core.errors import BookingError
from repositories import availability_repo
from utils.datetime_utils import hotel_today


def today() -> date:
    """Current hotel calendar date (patchable seam for deterministic tests)."""
    return hotel_today()


def parse_stay(check_in: str, check_out: str) -> list[date]:
    """Parses and validates stay nights `[check_in, check_out)`, raising BookingError on violation."""
    nights = availability_repo.parse_nights(check_in, check_out, error_factory=BookingError)
    current_day = today()
    if nights[0] < current_day:
        raise BookingError("Check-in cannot be in the past.")
    if nights[0] > current_day + timedelta(days=MAX_DAYS_AHEAD):
        raise BookingError(f"Bookings open up to {MAX_DAYS_AHEAD} days ahead.")
    if len(nights) > MAX_BOOKING_NIGHTS:
        raise BookingError(f"A booking can be at most {MAX_BOOKING_NIGHTS} nights.")
    return nights
