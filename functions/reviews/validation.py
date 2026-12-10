"""Input validation for guest Google review submissions."""

from core.errors import ReviewError
from reviews.constants import (
    MAX_BOOKING_ID_CHARS,
    MAX_REVIEW_MESSAGE_CHARS,
    MAX_REVIEW_NOTE_CHARS,
    MAX_STARS,
    MIN_STARS,
    REVIEW_CATEGORIES,
    REVIEW_OPTIONS,
)

_ALLOWED_CATEGORIES = frozenset(REVIEW_CATEGORIES)
_ALLOWED_OPTIONS = frozenset(REVIEW_OPTIONS)


def validate_submission(body: object) -> dict:
    """Validates and normalizes a `POST /submit_review` payload, raising ReviewError(400) on invalid input."""
    if not isinstance(body, dict):
        raise ReviewError(400, "Body must be a JSON object.")

    raw_booking_id = body.get("bookingId")
    if (
        not isinstance(raw_booking_id, str)
        or not raw_booking_id.strip()
        or len(raw_booking_id.strip()) > MAX_BOOKING_ID_CHARS
        or "/" in raw_booking_id
    ):
        raise ReviewError(400, "A valid booking ID is required.")
    booking_id = raw_booking_id.strip()

    stars = body.get("stars")
    if isinstance(stars, bool) or not isinstance(stars, int) or not (MIN_STARS <= stars <= MAX_STARS):
        raise ReviewError(400, f"Please choose a star rating between {MIN_STARS} and {MAX_STARS}.")

    raw_ratings = body.get("ratings")
    if not isinstance(raw_ratings, dict):
        raise ReviewError(400, "Please rate each aspect of your stay.")

    if set(raw_ratings.keys()) != _ALLOWED_CATEGORIES:
        raise ReviewError(400, "Please select a rating for every category.")

    ratings: dict[str, str] = {}
    for category in REVIEW_CATEGORIES:
        choice = raw_ratings.get(category)
        if not isinstance(choice, str) or choice not in _ALLOWED_OPTIONS:
            raise ReviewError(400, "Each rating must be Excellent, Good, Normal, or Bad.")
        ratings[category] = choice

    raw_note = body.get("note", "")
    if raw_note is None:
        raw_note = ""
    if not isinstance(raw_note, str):
        raise ReviewError(400, "Additional note must be text.")
    note = raw_note.strip()
    if len(note) > MAX_REVIEW_NOTE_CHARS:
        raise ReviewError(400, f"Keep additional notes under {MAX_REVIEW_NOTE_CHARS} characters.")

    raw_message = body.get("message")
    if not isinstance(raw_message, str) or not raw_message.strip():
        raise ReviewError(400, "Review message cannot be empty.")
    message = raw_message.strip()
    if len(message) > MAX_REVIEW_MESSAGE_CHARS:
        raise ReviewError(400, f"Keep the review message under {MAX_REVIEW_MESSAGE_CHARS} characters.")

    if body.get("acknowledgedGoogleReview") is not True:
        raise ReviewError(400, "Please confirm that this review will be added as a Google review.")

    return {
        "bookingId": booking_id,
        "stars": stars,
        "ratings": ratings,
        "note": note,
        "message": message,
        "acknowledgedGoogleReview": True,
    }
