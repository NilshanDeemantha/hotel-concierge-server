"""The cancellation and refund policy: how much of a paid booking is refunded, by days before check-in."""

from datetime import date

from payments.constants import REFUND_POLICY_TEXT as POLICY
from payments.constants import REFUND_TIERS as TIERS


def quote(check_in: str, total_lkr: int, today: date) -> dict:
    """What a guest gets back if they cancel today. A stay that has already started gets nothing (days is negative)."""
    days = (date.fromisoformat(check_in) - today).days
    percent = next((p for d, p in TIERS if days >= d), 0)
    return {"daysBeforeCheckIn": days, "refundPercent": percent, "deductPercent": 100 - percent,
            "refundLKR": total_lkr * percent // 100}
