"""Tests for the 7:00 AM check-in day AI reminder scheduler and generator."""

from datetime import date
from unittest.mock import MagicMock, patch

import pytest

import main
from concierge.handlers import checkin_reminder
from concierge.runtime import reminders
from fakes import Db, Store

TODAY = date(2026, 12, 20)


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


@pytest.fixture
def world():
    store = Store()
    store.put("conversations/c1", {"uid": "u1", "messageCount": 2})
    store.put("conversations/c2", {"uid": "u2", "messageCount": 1})
    store.put(
        "rooms/r1",
        {
            "number": "202",
            "name": "Ocean Breeze",
            "type": "Deluxe Suite",
            "amenities": ["King bed", "Sea view", "Living area", "Bathtub"],
            "notice": "Second floor, stairs only",
            "active": True,
        },
    )
    store.put("bookings/b1", booking())
    # Should be ignored: unpaid, cancelled, or different check-in date.
    store.put("bookings/b-pending", booking(bookingId="b-pending", uid="u2", conversationId="c2", status="payment_pending"))
    store.put("bookings/b-cancelled", booking(bookingId="b-cancelled", uid="u2", conversationId="c2", status="cancelled"))
    store.put("bookings/b-tomorrow", booking(bookingId="b-tomorrow", uid="u2", conversationId="c2", checkIn="2026-12-21"))
    return store, Db(store)


def test_scheduler_runs_at_7am_sri_lanka_time_and_is_exported():
    assert "send_checkin_day_reminders" in main.__all__
    endpoint = checkin_reminder.send_checkin_day_reminders.__firebase_endpoint__
    assert endpoint.scheduleTrigger["schedule"] == "0 7 * * *"
    assert endpoint.scheduleTrigger["timeZone"] == "Asia/Colombo"
    assert any(secret["key"] == "GEMINI_API_KEY" for secret in endpoint.secretEnvironmentVariables)


def test_prompt_carries_authoritative_room_details_and_notice(world):
    store, _ = world
    prompt = reminders.build_reminder_prompt(store.docs["bookings/b1"], store.docs["rooms/r1"])
    for detail in (
        "Amara Perera",
        "TB-1A2B3C",
        "Ocean Breeze",
        "Deluxe Suite",
        "202",
        "20 December 2026 from 14:00",
        "23 December 2026 by 11:00",
        "2 adults and 1 child",
        "King bed, Sea view, Living area, Bathtub",
        "Second floor, stairs only",
    ):
        assert detail in prompt


@patch("concierge.runtime.reminders.GEMINI_API_KEY")
@patch("concierge.runtime.reminders.genai.Client")
def test_sends_ai_reminder_to_confirmed_checkins_today_and_is_idempotent(client, key, world):
    store, db = world
    ai_text = (
        "Good morning, Amara! We are expecting you at Thambili Bay Hotel today for booking TB-1A2B3C. "
        "Your Deluxe Suite, Ocean Breeze (room 202), with sea view and living area will be ready from 14:00. "
        "Please note it is on the second floor with stairs only, and reply here anytime to share your arrival time."
    )
    client().models.generate_content.return_value = MagicMock(text=ai_text)

    first = reminders.send_checkin_reminders(db, on_date=TODAY)
    assert first == {"checked": 1, "sent": 1, "skipped": 0, "failed": 0}

    msg_path = "messages/b1-checkin-reminder"
    assert msg_path in store.docs
    saved = store.docs[msg_path]
    assert saved["uid"] == "u1"
    assert saved["conversationId"] == "c1"
    assert saved["role"] == "assistant"
    assert saved["content"] == ai_text
    assert saved["reminderBookingId"] == "b1"
    assert saved["reminderType"] == "checkin_day"
    assert store.docs["conversations/c1"]["messageCount"] == 3
    assert client().models.generate_content.call_count == 1

    # Running a second time skips the already-sent booking without calling Gemini again.
    second = reminders.send_checkin_reminders(db, on_date=TODAY)
    assert second == {"checked": 1, "sent": 0, "skipped": 1, "failed": 0}
    assert client().models.generate_content.call_count == 1


@patch("concierge.runtime.reminders.GEMINI_API_KEY")
@patch("concierge.runtime.reminders.genai.Client")
def test_falls_back_cleanly_when_gemini_fails_or_omits_room_details(client, key, world):
    store, db = world
    client().models.generate_content.side_effect = RuntimeError("quota exceeded")

    done = reminders.send_checkin_reminders(db, on_date=TODAY)
    assert done == {"checked": 1, "sent": 1, "skipped": 0, "failed": 0}
    content = store.docs["messages/b1-checkin-reminder"]["content"]
    for detail in ("Good morning, Amara!", "TB-1A2B3C", "Ocean Breeze", "Deluxe Suite", "room 202", "14:00", "Second floor, stairs only"):
        assert detail in content

    # Also falls back when AI output drops the room number.
    client().models.generate_content.side_effect = None
    client().models.generate_content.return_value = MagicMock(text="Welcome today! Looking forward to seeing you.")
    fallback = reminders.generate_reminder_text(store.docs["bookings/b1"], store.docs["rooms/r1"])
    assert "room 202" in fallback and "TB-1A2B3C" in fallback


@patch("concierge.runtime.reminders.GEMINI_API_KEY")
@patch("concierge.runtime.reminders.genai.Client")
def test_one_booking_failure_does_not_block_other_guests(client, key, world):
    store, db = world
    store.put(
        "bookings/b2",
        booking(
            bookingId="b2",
            reference="TB-9Z8Y7X",
            uid="u2",
            conversationId="c2",
            guestName="Daniel Fernando",
            roomId="missing-room",
            roomNumber="305",
            roomName="Palm Villa",
            roomType="Villa",
        ),
    )
    client().models.generate_content.return_value = MagicMock(
        text="Good morning, Daniel! We are excited to welcome you today for TB-9Z8Y7X in Palm Villa (room 305) from 14:00."
    )

    real_save = reminders.chat.save_notice

    def flaky_save(conversation_id, uid, doc_id, text, **kwargs):
        if conversation_id == "c1":
            raise RuntimeError("transient firestore error")
        return real_save(conversation_id, uid, doc_id, text, **kwargs)

    with patch.object(reminders.chat, "save_notice", side_effect=flaky_save):
        done = reminders.send_checkin_reminders(db, on_date=TODAY)

    assert done == {"checked": 2, "sent": 1, "skipped": 0, "failed": 1}
    assert "messages/b2-checkin-reminder" in store.docs
    assert "room 305" in store.docs["messages/b2-checkin-reminder"]["content"]


def test_handler_invokes_send_checkin_reminders_with_firestore_client():
    with (
        patch("concierge.handlers.checkin_reminder.firestore.client") as client,
        patch("concierge.handlers.checkin_reminder.reminders.send_checkin_reminders", return_value={"checked": 0, "sent": 0, "skipped": 0, "failed": 0}) as run,
    ):
        checkin_reminder.send_checkin_day_reminders.__wrapped__(MagicMock())
    run.assert_called_once_with(client.return_value)
