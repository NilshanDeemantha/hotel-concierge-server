"""Stay window, party size, and booking read-back validation rules."""

import re
from datetime import date, timedelta

from bookings.constants import (
    MAX_ADULTS,
    MAX_BOOKING_NIGHTS,
    MAX_CHILDREN,
    MAX_DAYS_AHEAD,
    READ_BACK_REQUIRED_MESSAGE,
    ROOM_NUMBER_IN_TEXT_RE,
)
from core.errors import BookingError
from repositories import availability_repo
from utils.datetime_utils import hotel_today


def today() -> date:
    """Current hotel calendar date (patchable seam for deterministic tests)."""
    return hotel_today()


def validate_party(adults: int, children: int = 0) -> None:
    """Validates adult and child counts before creating a booking."""
    valid_adults = isinstance(adults, int) and not isinstance(adults, bool) and 1 <= adults <= MAX_ADULTS
    valid_children = isinstance(children, int) and not isinstance(children, bool) and 0 <= children <= MAX_CHILDREN
    if not (valid_adults and valid_children):
        raise BookingError(
            f"Ask the guest who is staying: how many adults (1 to {MAX_ADULTS}) and how many children (0 to {MAX_CHILDREN})."
        )


def read_back_problem(text: str, room_number: str, check_in: str, check_out: str, children: int) -> str:
    """Returns '' when Xenia's last message read back this exact booking (room, dates, total, party); else guidance.

    The model says `guest_has_confirmed=True` too easily, so we verify the assistant's prior read-back server-side.
    """
    normalized = (text or "").lower()
    rooms = set(ROOM_NUMBER_IN_TEXT_RE.findall(normalized))
    has_day = lambda iso: re.search(rf"(?<!\d){int(iso[8:10])}(?!\d)", normalized) is not None
    if (
        rooms != {room_number.lower()}
        or not (has_day(check_in) and has_day(check_out))
        or "lkr" not in normalized
        or "adult" not in normalized
        or (children > 0 and "child" not in normalized)
    ):
        return READ_BACK_REQUIRED_MESSAGE
    return ""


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
