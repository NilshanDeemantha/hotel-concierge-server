"""Constants, limits, refund tiers, and enum-derived Stripe event arrays for the payments domain."""

from datetime import timedelta

from core.config import CURRENCY_CODE
from core.enums import StripeEventType

CHECKOUT_HOST = "https://checkout.stripe.com/"
CURRENCY = CURRENCY_CODE
MINOR_UNITS = 100  # LKR uses two decimal places in Stripe amounts.

PAYMENT_WINDOW = timedelta(minutes=30)
STRIPE_MIN_LIFETIME = timedelta(minutes=30, seconds=30)  # Stripe minimum is 30 min; +30s margin.
MAX_PENDING_PER_GUEST = 2
WEBHOOK_MAX_BODY_BYTES = 256 * 1024  # Stripe events are a few KB.
EXPIRE_SCHEDULE = "every 30 minutes"

# Enum-derived Stripe webhook event groups.
PAID_WEBHOOK_EVENTS = (
    StripeEventType.CHECKOUT_COMPLETED,
    StripeEventType.ASYNC_PAYMENT_SUCCEEDED,
)
FAILED_WEBHOOK_EVENTS = (
    StripeEventType.CHECKOUT_EXPIRED,
    StripeEventType.ASYNC_PAYMENT_FAILED,
)

# (days before check-in, at least) -> percent of the payment that is refunded. First matching row wins.
REFUND_TIERS = ((30, 100), (21, 90), (14, 75), (7, 50), (0, 25))
REFUND_POLICY_TEXT = (
    "Cancellation and refunds: cancel 30 or more days before check-in for a full refund. "
    "21 to 29 days before check-in, 10% is deducted. 14 to 20 days before, 25% is deducted. "
    "7 to 13 days before, 50% is deducted. Within 7 days of check-in, 75% is deducted. "
    "The refund goes back to the card that paid, usually in 5 to 10 business days. "
    "A booking that is not paid in time is cancelled automatically and nothing is charged."
)
