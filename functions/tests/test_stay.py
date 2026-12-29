from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from concierge.context import stay
from concierge.runtime import reply
from concierge.runtime.effects import ReplyEffects
from core.config import HOTEL_TIMEZONE
from fakes import Db, Store

DURING = datetime(2026, 12, 21, 19, 0, tzinfo=HOTEL_TIMEZONE)
B = {
    "uid": "u1",
    "status": "confirmed",
    "reference": "TB-AAAAAA",
    "roomName": "Ocean Deluxe",
    "roomType": "Deluxe",
    "roomNumber": "202",
    "checkIn": "2026-12-20",
    "checkOut": "2026-12-23",
    "nights": 3,
    "adults": 2,
    "children": 1,
    "totalLKR": 90000,
    "checkInTime": "14:00",
    "checkOutTime": "11:00",
}


@pytest.fixture
def store():
    s = Store()
    s.put("bookings/b1", B)
    return s


def text(store, at=DURING):
    return stay.context("u1", Db(store), at)


def test_the_current_stay_names_room_dates_and_that_the_guest_is_staying(store):
    t = text(store)
    assert "TB-AAAAAA" in t and "Ocean Deluxe (room 202)" in t and "2026-12-20 to 2026-12-23" in t and "3 nights" in t and "2 adults and 1 child" in t
    assert "staying now" in t and "check-out by 11:00" in t


def test_saved_room_requests_are_listed_with_the_booking(store):
    assert "room requests" not in text(store)
    store.put("bookings/b1", {**B, "roomRequests": ["Extra bed", "Baby cot"]})
    assert "Saved room requests: Extra bed, Baby cot." in text(store)


def test_checked_in_appears_in_stay_context_and_checked_out_is_excluded(store):
    store.put("bookings/b1", {**B, "status": "checked_in"})
    assert "checked in" in text(store) and "staying now" in text(store)
    store.put("bookings/b1", {**B, "status": "checked_out"})
    assert "no current or upcoming bookings" in text(store)


def test_an_upcoming_booking_is_listed_with_its_payment_state(store):
    store.put("bookings/b2", {**B, "reference": "TB-BBBBBB", "status": "payment_pending", "checkIn": "2027-01-10", "checkOut": "2027-01-12"})
    t = text(store)
    assert t.index("TB-AAAAAA") < t.index("TB-BBBBBB") and "waiting for payment" in t


def test_cancelled_past_and_other_guests_bookings_are_left_out(store):
    store.put("bookings/b2", {**B, "reference": "TB-CANCEL", "status": "cancelled"})
    store.put("bookings/b3", {**B, "reference": "TB-PAST", "checkIn": "2026-11-01", "checkOut": "2026-11-03"})
    store.put("bookings/b4", {**B, "reference": "TB-OTHER", "uid": "u2"})
    t = text(store)
    assert "TB-AAAAAA" in t and "TB-CANCEL" not in t and "TB-PAST" not in t and "TB-OTHER" not in t


def test_after_checkout_the_guest_is_said_to_have_no_bookings(store):
    assert "no current or upcoming bookings" in text(store, datetime(2026, 12, 24, 9, 0, tzinfo=HOTEL_TIMEZONE))


def test_a_guest_with_no_bookings_is_told_so_but_a_failed_read_says_nothing():
    assert "no current or upcoming bookings" in stay.context("u9", Db(Store()), DURING)


def test_no_payment_details_or_name_are_included(store):
    store.put("bookings/b1", {**B, "stripeSessionId": "cs_secret", "guestName": "Amara"})
    t = text(store)
    assert "cs_secret" not in t and "Amara" not in t


def test_a_failed_read_gives_no_context_instead_of_an_error():
    class Broken:
        def collection(self, name):
            raise RuntimeError("down")

    assert stay.context("u1", Broken(), DURING) == ""


def test_the_reply_prompt_carries_the_guests_bookings():
    with (
        patch("concierge.prompts.builder.chat.recent_messages", return_value=[]),
        patch("concierge.runtime.reply.GEMINI_API_KEY"),
        patch("concierge.runtime.reply.genai.Client") as client,
        patch("concierge.prompts.builder.stay.context", return_value="BOOKINGS HERE"),
        patch("concierge.prompts.builder.memory.context", return_value="NOTES HERE"),
    ):
        client().models.generate_content.return_value = MagicMock(text="ok")
        reply.generate_reply({"conversationId": "c1", "uid": "u1", "content": "my room?"}, "m1", ReplyEffects())
    prompt = client().models.generate_content.call_args.kwargs["config"].system_instruction
    assert "BOOKINGS HERE\nNOTES HERE" in prompt


def test_active_dining_requests_appear_in_stay_context(store):
    store.put(
        "diningRequests/m1-dining",
        {
            "uid": "u1",
            "reference": "DR-ABC123",
            "meal": "dinner",
            "service": "room",
            "status": "requested",
            "items": [{"name": "Beef steak"}],
            "requestedFor": datetime(2026, 12, 21, 20, 0, tzinfo=HOTEL_TIMEZONE),
            "prepStartAt": datetime(2026, 12, 21, 19, 25, tzinfo=HOTEL_TIMEZONE),
        },
    )
    t = text(store)
    assert "DR-ABC123" in t and "Beef steak" in t and "7:25 pm" in t and "8:00 pm" in t
