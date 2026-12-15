"""Tests for the 9:00 AM check-out day Google review scheduler and POST /submit_review endpoint."""

from datetime import date
from unittest.mock import MagicMock, patch

import flask
import pytest
from firebase_admin.exceptions import FirebaseError
from werkzeug.test import EnvironBuilder

import main
from core.config import GOOGLE_REVIEW_URL
from core.errors import ReviewError
from fakes import Db, Store
from reviews import handlers, messages, service, validation

app = flask.Flask(__name__)
ORIGIN = "http://localhost:3000"
CHECKOUT_DAY = date(2026, 12, 23)


def booking(**changes):
    return {
        "bookingId": "b1",
        "reference": "TB-1A2B3C",
        "uid": "u1",
        "conversationId": "c1",
        "guestName": "Amara Perera",
        "roomId": "r1",
        "roomNumber": "202",
        "roomName": "Ocean Breeze",
        "roomType": "Deluxe Suite",
        "mealPlan": "HB",
        "checkIn": "2026-12-20",
        "checkOut": "2026-12-23",
        "nights": 3,
        "adults": 2,
        "children": 1,
        "checkInTime": "14:00",
        "checkOutTime": "11:00",
        "status": "confirmed",
        **changes,
    }


def valid_payload(**changes):
    return {
        "bookingId": "b1",
        "stars": 5,
        "ratings": {
            "room": "excellent",
            "food": "good",
            "place": "excellent",
            "value": "good",
            "service": "excellent",
        },
        "note": "Loved the sea breeze from the balcony.",
        "message": (
            "Had a wonderful 3-night stay at Thambili Bay Hotel in Ocean Breeze (Deluxe Suite, Room 202) on Half Board.\n\n"
            "Overall rating: 5/5 stars\n"
            "• Room: Excellent\n"
            "• Food: Good\n"
            "• Place & Location: Excellent\n"
            "• Value for Money: Good\n"
            "• Staff & Service: Excellent"
        ),
        "acknowledgedGoogleReview": True,
        **changes,
    }


def post_review(body, token="Bearer good", method="POST", headers=None) -> flask.Response:
    headers = {"Origin": ORIGIN, **({"Authorization": token} if token else {}), **(headers or {})}
    builder = EnvironBuilder(method=method, path="/", json=body, headers=headers)
    with app.request_context(builder.get_environ()):
        return main.submit_review(flask.request)


@pytest.fixture
def world():
    store = Store()
    store.put("conversations/c1", {"uid": "u1", "messageCount": 2})
    store.put("conversations/c2", {"uid": "u2", "messageCount": 1})
    store.put("bookings/b1", booking())
    # Should be ignored by the check-out scheduler: unpaid, cancelled, or different check-out date.
    store.put("bookings/b-pending", booking(bookingId="b-pending", uid="u2", conversationId="c2", status="payment_pending"))
    store.put("bookings/b-cancelled", booking(bookingId="b-cancelled", uid="u2", conversationId="c2", status="cancelled"))
    store.put("bookings/b-tomorrow", booking(bookingId="b-tomorrow", uid="u2", conversationId="c2", checkOut="2026-12-24"))
    return store, Db(store)


def test_scheduler_runs_at_9am_sri_lanka_time_and_functions_are_exported():
    assert "send_checkout_day_reviews" in main.__all__
    assert "submit_review" in main.__all__
    assert GOOGLE_REVIEW_URL == "https://search.google.com/local/writereview?placeid=ChIJiR-8v89z4ToRi-o8ocE9STY"
    endpoint = handlers.send_checkout_day_reviews.__firebase_endpoint__
    assert endpoint.scheduleTrigger["schedule"] == "0 9 * * *"
    assert endpoint.scheduleTrigger["timeZone"] == "Asia/Colombo"


def test_templated_checkout_message_includes_room_stay_details_and_google_review_notice():
    text = messages.build_checkout_review_text(booking())
    for expected in (
        "Good morning, Amara!",
        "Ocean Breeze",
        "Deluxe Suite",
        "Room 202",
        "TB-1A2B3C",
        "20 December 2026 to 23 December 2026",
        "3 nights",
        "Half Board",
        "11:00",
        "Google review",
    ):
        assert expected in text

    attachment = messages.build_checkout_review_attachment(booking())
    assert attachment == {
        "bookingId": "b1",
        "reference": "TB-1A2B3C",
        "roomName": "Ocean Breeze",
        "roomType": "Deluxe Suite",
        "roomNumber": "202",
        "mealPlan": "Half Board",
        "checkIn": "2026-12-20",
        "checkOut": "2026-12-23",
        "nights": 3,
        "googleReviewUrl": GOOGLE_REVIEW_URL,
        "status": "pending",
    }


def test_sends_templated_review_invite_to_confirmed_checkouts_and_is_idempotent(world):
    store, db = world

    first = service.send_checkout_review_requests(db, on_date=CHECKOUT_DAY)
    assert first == {"checked": 1, "sent": 1, "skipped": 0, "failed": 0}

    msg_path = "messages/b1-checkout-review"
    assert msg_path in store.docs
    saved = store.docs[msg_path]
    assert saved["uid"] == "u1"
    assert saved["conversationId"] == "c1"
    assert saved["role"] == "assistant"
    assert saved["reviewBookingId"] == "b1"
    assert saved["reminderBookingId"] == "b1"
    assert saved["reminderType"] == "checkout_review"
    assert saved["review"]["googleReviewUrl"] == GOOGLE_REVIEW_URL
    assert saved["review"]["status"] == "pending"
    assert store.docs["conversations/c1"]["messageCount"] == 3

    # Running a second time skips the already-sent booking cleanly.
    second = service.send_checkout_review_requests(db, on_date=CHECKOUT_DAY)
    assert second == {"checked": 1, "sent": 0, "skipped": 1, "failed": 0}
    assert store.docs["conversations/c1"]["messageCount"] == 3


def test_one_booking_failure_does_not_block_other_checkout_guests(world):
    store, db = world
    store.put(
        "bookings/b2",
        booking(
            bookingId="b2",
            reference="TB-9Z8Y7X",
            uid="u2",
            conversationId="c2",
            guestName="Daniel Fernando",
            roomNumber="305",
            roomName="Palm Villa",
            roomType="Villa",
        ),
    )

    real_append = service.messages_repo.append_message

    def flaky_append(db_arg, conv_ref, **kwargs):
        if conv_ref.id == "c1":
            raise RuntimeError("transient firestore error")
        return real_append(db_arg, conv_ref, **kwargs)

    with patch.object(service.messages_repo, "append_message", side_effect=flaky_append):
        done = service.send_checkout_review_requests(db, on_date=CHECKOUT_DAY)

    assert done == {"checked": 2, "sent": 1, "skipped": 0, "failed": 1}
    assert "messages/b2-checkout-review" in store.docs
    assert "Palm Villa" in store.docs["messages/b2-checkout-review"]["content"]


def test_scheduler_handler_invokes_send_checkout_review_requests():
    with (
        patch("reviews.handlers.firestore.client") as client,
        patch(
            "reviews.handlers.service.send_checkout_review_requests",
            return_value={"checked": 0, "sent": 0, "skipped": 0, "failed": 0},
        ) as run,
    ):
        handlers.send_checkout_day_reviews.__wrapped__(MagicMock())
    run.assert_called_once_with(client.return_value)


def test_validate_submission_accepts_valid_payload_and_rejects_bad_inputs():
    cleaned = validation.validate_submission(valid_payload(note="  Great balcony  "))
    assert cleaned["bookingId"] == "b1"
    assert cleaned["stars"] == 5
    assert cleaned["note"] == "Great balcony"
    assert cleaned["acknowledgedGoogleReview"] is True

    bad_cases = [
        None,
        [],
        valid_payload(bookingId=""),
        valid_payload(bookingId="bad/path"),
        valid_payload(stars=0),
        valid_payload(stars=6),
        valid_payload(stars=True),
        valid_payload(stars="5"),
        valid_payload(ratings={"room": "excellent"}),  # missing categories
        valid_payload(ratings={**valid_payload()["ratings"], "extra": "good"}),
        valid_payload(ratings={**valid_payload()["ratings"], "food": "awesome"}),
        valid_payload(note=123),
        valid_payload(note="x" * 501),
        valid_payload(message="   "),
        valid_payload(message="x" * 1501),
        valid_payload(acknowledgedGoogleReview=False),
    ]
    for case in bad_cases:
        with pytest.raises(ReviewError) as err:
            validation.validate_submission(case)
        assert err.value.status == 400


def test_submit_review_persists_review_and_updates_chat_message(world):
    store, db = world
    service.send_checkout_review_requests(db, on_date=CHECKOUT_DAY)

    result = service.submit_review(db, uid="u1", payload=validation.validate_submission(valid_payload()), today=CHECKOUT_DAY)
    assert result == {
        "reviewId": "b1",
        "bookingId": "b1",
        "status": "submitted",
        "stars": 5,
        "googleReviewUrl": GOOGLE_REVIEW_URL,
    }

    stored_review = store.docs["reviews/b1"]
    assert stored_review["uid"] == "u1"
    assert stored_review["stars"] == 5
    assert stored_review["ratings"]["room"] == "excellent"
    assert stored_review["ratings"]["value"] == "good"
    assert stored_review["googleReviewUrl"] == GOOGLE_REVIEW_URL
    assert stored_review["acknowledgedGoogleReview"] is True

    updated_message = store.docs["messages/b1-checkout-review"]
    assert updated_message["review"]["status"] == "submitted"
    assert updated_message["review"]["stars"] == 5
    assert "Overall rating: 5/5 stars" in updated_message["review"]["reviewText"]

    # Duplicate submission for the same stay is rejected with 409.
    with pytest.raises(ReviewError) as dup:
        service.submit_review(db, uid="u1", payload=validation.validate_submission(valid_payload()), today=CHECKOUT_DAY)
    assert dup.value.status == 409


def test_submit_review_enforces_ownership_status_and_checkout_day(world):
    _, db = world
    payload = validation.validate_submission(valid_payload())

    # Wrong user (IDOR) -> 404
    with pytest.raises(ReviewError) as wrong_user:
        service.submit_review(db, uid="other-user", payload=payload, today=CHECKOUT_DAY)
    assert wrong_user.value.status == 404

    # Pending / cancelled booking -> 400
    with pytest.raises(ReviewError) as pending:
        service.submit_review(db, uid="u2", payload={**payload, "bookingId": "b-pending"}, today=CHECKOUT_DAY)
    assert pending.value.status == 400

    # Before check-out day without invite -> 400
    with pytest.raises(ReviewError) as too_early:
        service.submit_review(db, uid="u1", payload=payload, today=date(2026, 12, 22))
    assert too_early.value.status == 400


@patch("reviews.handlers.firestore.client")
@patch("reviews.handlers.service.submit_review")
@patch("core.http.auth.verify_id_token")
def test_submit_review_http_endpoint_auth_and_validation(verify, submit, db_client):
    # Missing / invalid auth -> 401
    assert post_review(valid_payload(), token=None).status_code == 401
    verify.side_effect = FirebaseError("unauthenticated", "expired")
    assert post_review(valid_payload()).status_code == 401

    # Internal staff roles -> 403
    verify.side_effect = None
    for claims in (
        {"uid": "u1", "admin": True},
        {"uid": "u1", "restaurant": True},
        {"uid": "u1", "roomService": True},
    ):
        verify.return_value = claims
        assert post_review(valid_payload()).status_code == 403

    # Bad method / invalid body -> 405 / 400
    verify.return_value = {"uid": "u1"}
    assert post_review(None, method="GET").status_code == 405
    assert post_review(valid_payload(stars=0)).status_code == 400
    submit.assert_not_called()

    # Happy path -> 201
    submit.return_value = {
        "reviewId": "b1",
        "bookingId": "b1",
        "status": "submitted",
        "stars": 5,
        "googleReviewUrl": GOOGLE_REVIEW_URL,
    }
    response = post_review(valid_payload())
    assert response.status_code == 201
    assert response.get_json()["status"] == "submitted"
    submit.assert_called_once()
