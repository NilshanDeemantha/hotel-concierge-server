"""Firebase Cloud Functions handlers for check-out Google review scheduling and submission."""

from firebase_admin import firestore
from firebase_functions import https_fn, options, scheduler_fn

from core.config import POST_ONLY_CORS
from core.errors import ReviewError
from core.http import parse_json_object, run_post_endpoint, verify_bearer_claims
from reviews import service, validation
from reviews.constants import (
    CHECKOUT_REVIEW_SCHEDULE,
    CHECKOUT_REVIEW_TIMEZONE,
    SUBMIT_REVIEW_MAX_BODY_BYTES,
)


@scheduler_fn.on_schedule(
    schedule=CHECKOUT_REVIEW_SCHEDULE,
    timezone=scheduler_fn.Timezone(CHECKOUT_REVIEW_TIMEZONE),
    retry_count=0,
    memory=options.MemoryOption.MB_256,
)
def send_checkout_day_reviews(event: scheduler_fn.ScheduledEvent) -> None:
    """Sends a 9:00 AM hotel-time templated Google review invitation to guests checking out today."""
    done = service.send_checkout_review_requests(firestore.client())
    print(f"send_checkout_day_reviews: {done}")


@https_fn.on_request(cors=POST_ONLY_CORS)
def submit_review(req: https_fn.Request) -> https_fn.Response:
    """Authenticates the guest, validates and stores their stay review, and updates the chat invite card."""

    def handle() -> tuple[dict, int]:
        claims = verify_bearer_claims(req, error_cls=ReviewError)
        if claims.get("admin") is True or claims.get("restaurant") is True:
            raise ReviewError(403, "Guest reviews are not available for internal staff accounts.")
        body = parse_json_object(req)
        validated = validation.validate_submission(body)
        saved = service.submit_review(firestore.client(), uid=claims["uid"], payload=validated)
        return saved, 201

    return run_post_endpoint(req, max_body_bytes=SUBMIT_REVIEW_MAX_BODY_BYTES, label="submit_review", handler=handle)
