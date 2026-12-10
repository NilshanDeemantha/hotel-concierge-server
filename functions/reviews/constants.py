"""Constants, schedule configuration, and validation limits for check-out Google reviews."""

from core.enums import ReviewCategory, ReviewOption

# Scheduled check-out day Google review invitation (09:00 every morning in Sri Lanka hotel time).
CHECKOUT_REVIEW_SCHEDULE = "0 9 * * *"
CHECKOUT_REVIEW_TIMEZONE = "Asia/Colombo"

# Request payload and field bounds for POST /submit_review.
SUBMIT_REVIEW_MAX_BODY_BYTES = 8192
MIN_STARS = 1
MAX_STARS = 5
MAX_BOOKING_ID_CHARS = 80
MAX_REVIEW_NOTE_CHARS = 500
MAX_REVIEW_MESSAGE_CHARS = 1500

REVIEW_CATEGORIES = ReviewCategory.values()
REVIEW_OPTIONS = ReviewOption.values()
