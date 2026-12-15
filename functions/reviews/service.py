"""Business orchestration for scheduled check-out review invites and guest review submissions."""

import traceback
from datetime import date

from google.api_core.exceptions import AlreadyExists

from core.config import GOOGLE_REVIEW_URL
from core.enums import BookingStatus, Collection, MessageRole, ReviewMessageStatus
from core.errors import ReviewError
from repositories import bookings_repo, messages_repo, reviews_repo
from reviews.messages import (
    build_checkout_review_attachment,
    build_checkout_review_text,
    checkout_review_doc_id,
)
from utils.datetime_utils import hotel_today


def send_checkout_review_requests(db, on_date: date | None = None) -> dict[str, int]:
    """Sends a templated 9:00 AM check-out Google review invite to each confirmed booking checking out today."""
    target = on_date or hotel_today()
    bookings = bookings_repo.list_confirmed_checkouts_on(db, f"{target:%Y-%m-%d}")
    counts = {"checked": len(bookings), "sent": 0, "skipped": 0, "failed": 0}

    for booking in bookings:
        booking_id = booking.get("bookingId") or ""
        conversation_id = booking.get("conversationId") or ""
        uid = booking.get("uid") or ""
        if not booking_id or not conversation_id or not uid:
            counts["skipped"] += 1
            continue

        doc_id = checkout_review_doc_id(booking_id)
        try:
            if messages_repo.message_exists(db, doc_id):
                counts["skipped"] += 1
                continue

            conversation_ref = db.collection(Collection.CONVERSATIONS).document(conversation_id)
            messages_repo.append_message(
                db,
                conversation_ref,
                uid=uid,
                role=MessageRole.ASSISTANT,
                content=build_checkout_review_text(booking),
                doc_id=doc_id,
                create_only=True,
                extra_message_fields={
                    "review": build_checkout_review_attachment(booking),
                    "reviewBookingId": booking_id,
                    "reminderBookingId": booking_id,
                    "reminderType": "checkout_review",
                },
            )
            counts["sent"] += 1
        except AlreadyExists:
            counts["skipped"] += 1
        except Exception:
            counts["failed"] += 1
            print(f"send_checkout_review_requests failed for booking {booking_id}")
            traceback.print_exc()

    return counts


def submit_review(db, *, uid: str, payload: dict, today: date | None = None) -> dict:
    """Validates booking ownership/eligibility, stores `reviews/{bookingId}`, and marks the chat invite submitted."""
    booking_id = payload["bookingId"]
    booking = bookings_repo.get_booking(db, booking_id)
    if not booking or booking.get("uid") != uid:
        raise ReviewError(404, "We could not find that booking on your account.")

    status = booking.get("status")
    if status not in (BookingStatus.CONFIRMED, BookingStatus.CHECKED_IN, BookingStatus.CHECKED_OUT):
        raise ReviewError(400, "Only confirmed stays can be reviewed.")

    today_iso = f"{(today or hotel_today()):%Y-%m-%d}"
    check_out = str(booking.get("checkOut") or "")
    invite_exists = messages_repo.message_exists(db, checkout_review_doc_id(booking_id))
    if status != BookingStatus.CHECKED_OUT and not invite_exists and (not check_out or check_out > today_iso):
        raise ReviewError(400, "Reviews open on your check-out day.")

    record = {
        "reference": (booking.get("reference") or "").strip(),
        "uid": uid,
        "conversationId": booking.get("conversationId") or "",
        "guestName": booking.get("guestName") or "",
        "roomId": booking.get("roomId") or "",
        "roomNumber": str(booking.get("roomNumber") or ""),
        "roomName": booking.get("roomName") or "",
        "roomType": booking.get("roomType") or "",
        "mealPlan": booking.get("mealPlan") or "",
        "checkIn": booking.get("checkIn") or "",
        "checkOut": check_out,
        "nights": int(booking.get("nights") or 0),
        "stars": payload["stars"],
        "ratings": payload["ratings"],
        "note": payload["note"],
        "message": payload["message"],
        "googleReviewUrl": GOOGLE_REVIEW_URL,
        "acknowledgedGoogleReview": True,
    }

    try:
        reviews_repo.create_review(db, booking_id, record)
    except AlreadyExists:
        raise ReviewError(409, "You have already submitted a review for this stay.")

    messages_repo.update_review_message_submitted(
        db,
        booking_id,
        stars=payload["stars"],
        review_text=payload["message"],
    )

    return {
        "reviewId": booking_id,
        "bookingId": booking_id,
        "status": ReviewMessageStatus.SUBMITTED.value,
        "stars": payload["stars"],
        "googleReviewUrl": GOOGLE_REVIEW_URL,
    }
