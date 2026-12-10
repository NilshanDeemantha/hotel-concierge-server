"""Tests for daily 6:00 PM auto-archiving (2 days post-checkout) and manual admin archiving."""

from datetime import date
from unittest.mock import MagicMock, patch

import pytest

import main
from admin import archive as admin_archive, staff_message
from concierge.handlers import archive_conversations
from concierge.runtime import archiving, chat
from core.errors import AdminError
from fakes import Db, Store

RUN_DATE = date(2026, 12, 12)  # 2 days after 2026-12-10 check-out


def booking(**changes):
    return {
        "bookingId": "b1",
        "reference": "TB-1A2B3C",
        "uid": "u1",
        "conversationId": "c1",
        "guestName": "Amara Perera",
        "checkIn": "2026-12-07",
        "checkOut": "2026-12-10",
        "status": "confirmed",
        **changes,
    }


@pytest.fixture
def world():
    store = Store()
    store.put("conversations/c1", {"uid": "u1", "messageCount": 3, "needsAdmin": False})
    store.put("conversations/c2", {"uid": "u2", "messageCount": 2, "needsAdmin": False, "archived": True})
    store.put("conversations/c3", {"uid": "u3", "messageCount": 4, "needsAdmin": True, "escalationReason": "Lost bag"})
    store.put("conversations/c4", {"uid": "u4", "messageCount": 5, "needsAdmin": False})
    store.put("bookings/b1", booking())
    # Already archived conversation -> skipped
    store.put("bookings/b2", booking(bookingId="b2", uid="u2", conversationId="c2"))
    # Escalated conversation waiting on staff -> skipped
    store.put("bookings/b3", booking(bookingId="b3", uid="u3", conversationId="c3"))
    # Guest with a newer upcoming booking -> skipped
    store.put("bookings/b4-old", booking(bookingId="b4-old", uid="u4", conversationId="c4"))
    store.put(
        "bookings/b4-new",
        booking(bookingId="b4-new", uid="u4", conversationId="c4", checkIn="2026-12-18", checkOut="2026-12-20"),
    )
    # Wrong check-out date or non-confirmed booking -> ignored by query
    store.put("bookings/b-yesterday", booking(bookingId="b-yesterday", uid="u5", conversationId="c5", checkOut="2026-12-11"))
    store.put("bookings/b-cancelled", booking(bookingId="b-cancelled", uid="u6", conversationId="c6", status="cancelled"))
    return store, Db(store)


def test_scheduler_runs_at_6pm_sri_lanka_time_and_functions_are_exported():
    assert "archive_checked_out_conversations" in main.__all__
    assert "admin_archive_conversation" in main.__all__
    endpoint = archive_conversations.archive_checked_out_conversations.__firebase_endpoint__
    assert endpoint.scheduleTrigger["schedule"] == "0 18 * * *"
    assert endpoint.scheduleTrigger["timeZone"] == "Asia/Colombo"


def test_auto_archive_archives_only_eligible_conversations_2_days_after_checkout(world):
    store, db = world

    first = archiving.archive_checked_out_conversations(db, on_date=RUN_DATE)
    assert first == {"checked": 4, "archived": 1, "skipped": 3, "failed": 0}

    assert store.docs["conversations/c1"]["archived"] is True
    assert store.docs["conversations/c1"]["archivedReason"] == "auto_checkout"
    assert store.docs["conversations/c1"]["needsAdmin"] is False
    # Skipped cases remain untouched.
    assert store.docs["conversations/c3"]["needsAdmin"] is True
    assert store.docs["conversations/c3"].get("archived") is not True
    assert store.docs["conversations/c4"].get("archived") is not True

    # Running a second time is idempotent.
    second = archiving.archive_checked_out_conversations(db, on_date=RUN_DATE)
    assert second == {"checked": 4, "archived": 0, "skipped": 4, "failed": 0}


def test_scheduler_handler_invokes_archive_checked_out_conversations():
    with (
        patch("concierge.handlers.archive_conversations.firestore.client") as client,
        patch(
            "concierge.handlers.archive_conversations.archiving.archive_checked_out_conversations",
            return_value={"checked": 0, "archived": 0, "skipped": 0, "failed": 0},
        ) as run,
    ):
        archive_conversations.archive_checked_out_conversations.__wrapped__(MagicMock())
    run.assert_called_once_with(client.return_value)


def test_manual_admin_archive_and_unarchive_and_validation(world):
    store, db = world
    with patch("admin.archive.firestore.client", return_value=db):
        # A thread waiting on staff cannot be archived; its open request stays untouched.
        with pytest.raises(AdminError) as waiting:
            admin_archive.set_archived({"conversationId": "c3", "archived": True})
        assert waiting.value.status == 409
        assert store.docs["conversations/c3"]["needsAdmin"] is True
        assert store.docs["conversations/c3"]["escalationReason"] == "Lost bag"
        assert store.docs["conversations/c3"].get("archived") is not True

        # Archiving a thread that is not waiting marks it archived.
        res = admin_archive.set_archived({"conversationId": "c1", "archived": True})
        assert res == {"conversationId": "c1", "archived": True}
        assert store.docs["conversations/c1"]["archived"] is True
        assert store.docs["conversations/c1"]["archivedReason"] == "manual"

        # Unarchiving restores it to active.
        res_un = admin_archive.set_archived({"conversationId": "c1", "archived": False})
        assert res_un == {"conversationId": "c1", "archived": False}
        assert store.docs["conversations/c1"]["archived"] is False
        assert store.docs["conversations/c1"]["archivedReason"] is None

        # Invalid inputs -> 400; missing conversation -> 404.
        for bad in ({"conversationId": ""}, {"conversationId": "a/b"}, {"conversationId": "c1", "archived": "yes"}):
            with pytest.raises(AdminError) as err:
                admin_archive.set_archived(bad)
            assert err.value.status == 400

        with pytest.raises(AdminError) as missing:
            admin_archive.set_archived({"conversationId": "nope", "archived": True})
        assert missing.value.status == 404


def test_guest_or_staff_message_reactivates_archived_conversation(world):
    store, db = world
    assert store.docs["conversations/c2"]["archived"] is True

    with patch("admin.staff_message.firestore.client", return_value=db):
        staff_message.send_staff_message({"conversationId": "c2", "text": "Happy to help!"})
    assert store.docs["conversations/c2"]["archived"] is False
    assert store.docs["conversations/c2"]["archivedReason"] is None

    store.docs["conversations/c2"]["archived"] = True
    with (
        patch("concierge.runtime.chat.firestore.client", return_value=db),
        patch("concierge.runtime.chat.messages_repo.ensure_conversation_ref", return_value=db.collection("conversations").document("c2")),
    ):
        chat.add_user_message("u2", "Hi, I would like to book again")
    assert store.docs["conversations/c2"]["archived"] is False
    assert store.docs["conversations/c2"]["archivedReason"] is None
