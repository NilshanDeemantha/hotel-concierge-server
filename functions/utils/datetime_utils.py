"""Hotel timezone clock, ISO date parsing, night-range expansion, and guest-facing date formatting."""

import re
from datetime import date, datetime, timedelta, timezone

from core.config import HOTEL_TIMEZONE

ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def utc_now() -> datetime:
    """Current timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


def hotel_now() -> datetime:
    """Current timezone-aware timestamp in Sri Lanka (Asia/Colombo) hotel time."""
    return datetime.now(HOTEL_TIMEZONE)


def hotel_today() -> date:
    """Today's calendar date in Sri Lanka hotel time."""
    return hotel_now().date()


def parse_iso_date(value: object) -> date | None:
    """Parses a strict YYYY-MM-DD string into a date, returning None when invalid."""
    if not isinstance(value, str) or not ISO_DATE_RE.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def expand_nights(first: date, last: date) -> list[date]:
    """Lists every night from `first` (inclusive) up to `last` (exclusive)."""
    return [first + timedelta(days=offset) for offset in range((last - first).days)]


def parse_hotel_moment(day: object, clock: object, fallback_clock: str) -> datetime | None:
    """Combines an ISO date string and HH:MM clock into a hotel-timezone datetime."""
    try:
        return datetime.fromisoformat(f"{day}T{clock or fallback_clock}").replace(tzinfo=HOTEL_TIMEZONE)
    except (TypeError, ValueError):
        return None


def format_long_date(iso_date: str) -> str:
    """Formats YYYY-MM-DD as a human-readable date such as '20 December 2026'."""
    parsed = date.fromisoformat(iso_date)
    return f"{parsed.day} {parsed:%B %Y}"


def format_hotel_time(when: datetime) -> str:
    """Formats a timestamp for guest messages in Sri Lanka time."""
    local = when.astimezone(HOTEL_TIMEZONE)
    return f"{local:%H:%M} on {local.day} {local:%B %Y} (Sri Lanka time)"


def format_hotel_clock(when: datetime) -> str:
    """Formats a timestamp as a friendly 12-hour Sri Lanka clock (e.g. '7:25 pm')."""
    local = when.astimezone(HOTEL_TIMEZONE)
    hour = local.hour % 12 or 12
    meridiem = "am" if local.hour < 12 else "pm"
    return f"{hour}:{local.minute:02d} {meridiem}"


def format_hotel_clock_and_date(when: datetime) -> str:
    """Formats a timestamp as '7:25 pm on 21 December 2026 (Sri Lanka time)'."""
    local = when.astimezone(HOTEL_TIMEZONE)
    return f"{format_hotel_clock(local)} on {local.day} {local:%B %Y} (Sri Lanka time)"
