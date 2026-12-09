"""Guest-facing currency and grammar formatting helpers."""

from core.config import CURRENCY_LABEL


def format_lkr(amount: int) -> str:
    """Formats a whole-number LKR amount with thousands separators (e.g. 'LKR 96,000')."""
    return f"{CURRENCY_LABEL} {amount:,}"


def pluralize(count: int, singular: str, plural: str | None = None) -> str:
    """Returns singular for 1 and plural otherwise."""
    return singular if count == 1 else (plural or f"{singular}s")
