"""Stripe Checkout settings, secrets, and minor-unit conversion helpers."""

from firebase_functions.params import SecretParam

from core.config import HOTEL_TIMEZONE, SITE_URL
from payments.constants import (
    CHECKOUT_HOST,
    CURRENCY,
    MAX_PENDING_PER_GUEST,
    MINOR_UNITS,
    PAYMENT_WINDOW,
    STRIPE_MIN_LIFETIME,
)
from utils.datetime_utils import format_hotel_time

# Secrets stored in Google Secret Manager (never in code or the web repository).
STRIPE_SECRET_KEY = SecretParam("STRIPE_SECRET_KEY")
STRIPE_WEBHOOK_SECRET = SecretParam("STRIPE_CHECKOUT_WEBHOOK_KEY")

TZ = HOTEL_TIMEZONE


def minor_units(amount: int) -> int:
    """Converts whole rupees to Stripe's smallest currency unit."""
    return amount * MINOR_UNITS


def is_live_key(key: str) -> bool:
    """Returns True when the Stripe API key belongs to live mode."""
    return key.startswith(("sk_live_", "rk_live_"))


format_time = format_hotel_time
__all__ = [
    "STRIPE_SECRET_KEY",
    "STRIPE_WEBHOOK_SECRET",
    "SITE_URL",
    "CHECKOUT_HOST",
    "CURRENCY",
    "MINOR_UNITS",
    "PAYMENT_WINDOW",
    "STRIPE_MIN_LIFETIME",
    "MAX_PENDING_PER_GUEST",
    "TZ",
    "minor_units",
    "is_live_key",
    "format_time",
]
