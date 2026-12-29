"""Things a guest wants ready in the room (an extra bed, a cot): added by admins and by Xenia, kept on the booking."""

from unittest.mock import patch

import flask
import pytest
from firebase_admin import firestore
from werkzeug.test import EnvironBuilder

import main
from concierge.tools import ToolContext, make_tools
from fakes import Db, Store, retrying

app = flask.Flask(__name__)
BOOKING = "bookings/b1"
ADMIN = {"uid": "a1", "admin": True}


@pytest.fixture
def store():
    store = Store()
    store.put(BOOKING, {"uid": "u1", "reference": "TB-AAAAAA", "status": "confirmed", "roomId": "r1"})
    store.put("bookings/other", {"uid": "u2", "reference": "TB-BBBBBB", "status": "confirmed", "roomId": "r2"})
    return store


def saved(store, path=BOOKING):
    return store.docs[path].get("roomRequests")


# --- admins and front desk ----------------------------------------------------------------------------------------

@pytest.fixture
def change(store):
    def call(body, claims=ADMIN):
        headers = {"Authorization": "Bearer good"} if claims else {}
        builder = EnvironBuilder(method="POST", path="/", json=body, headers=headers)
        with patch("core.http.auth.verify_id_token", return_value=claims), \
                patch.object(firestore, "client", lambda: Db(store)), \
                patch.object(firestore, "transactional", retrying), \
                app.request_context(builder.get_environ()):
            response = main.admin_change_room_request(flask.request)
        return response.status_code, response.get_json()
    return call


def test_requests_are_added_in_order_and_removed(change, store):
    assert change({"bookingId": "b1", "request": " Extra   bed ", "add": True}) == (200, {"roomRequests": ["Extra bed"]})
    change({"bookingId": "b1", "request": "Baby cot", "add": True})
    assert saved(store) == ["Extra bed", "Baby cot"]
    assert change({"bookingId": "b1", "request": "extra bed", "add": False}) == (200, {"roomRequests": ["Baby cot"]})
    assert saved(store) == ["Baby cot"]
    assert store.docs[BOOKING]["reference"] == "TB-AAAAAA" and saved(store, "bookings/other") is None


def test_the_same_request_is_kept_once_and_removing_a_missing_one_is_fine(change, store):
    change({"bookingId": "b1", "request": "Extra bed", "add": True})
    assert change({"bookingId": "b1", "request": "EXTRA BED", "add": True}) == (200, {"roomRequests": ["Extra bed"]})
    assert change({"bookingId": "b1", "request": "Cot", "add": False}) == (200, {"roomRequests": ["Extra bed"]})


def test_two_people_adding_at_once_keep_both(change, store):
    store.before_commit = lambda: store.put(BOOKING, {**store.docs[BOOKING], "roomRequests": ["Baby cot"]})
    change({"bookingId": "b1", "request": "Extra bed", "add": True})
    assert saved(store) == ["Baby cot", "Extra bed"]


@pytest.mark.parametrize("body, status", [
    ({"request": "Cot", "add": True}, 400),
    ({"bookingId": "a/b", "request": "Cot", "add": True}, 400),
    ({"bookingId": 5, "request": "Cot", "add": True}, 400),
    ({"bookingId": "nope", "request": "Cot", "add": True}, 404),
    ({"bookingId": "b1", "add": True}, 400),
    ({"bookingId": "b1", "request": "  ", "add": True}, 400),
    ({"bookingId": "b1", "request": ["Cot"], "add": True}, 400),
    ({"bookingId": "b1", "request": "x" * 81, "add": True}, 400),
    ({"bookingId": "b1", "request": "Cot"}, 400),
    ({"bookingId": "b1", "request": "Cot", "add": "yes"}, 400),
])
def test_a_bad_change_is_refused(change, store, body, status):
    assert change(body)[0] == status
    assert saved(store) is None


@pytest.mark.parametrize("booking_status, status", [
    ("payment_pending", 200), ("confirmed", 200), ("checked_in", 200), ("checked_out", 409), ("cancelled", 409),
])
def test_only_a_booking_still_to_come_or_staying_can_change(change, store, booking_status, status):
    store.docs[BOOKING]["status"] = booking_status
    assert change({"bookingId": "b1", "request": "Extra bed", "add": True})[0] == status
    assert saved(store) == (["Extra bed"] if status == 200 else None)


def test_a_booking_has_at_most_ten_requests(change, store):
    store.docs[BOOKING]["roomRequests"] = [f"Item {n}" for n in range(10)]
    assert change({"bookingId": "b1", "request": "One more", "add": True})[0] == 409
    assert len(saved(store)) == 10


@pytest.mark.parametrize("claims, status", [
    (None, 401), ({"uid": "u1"}, 403), ({"uid": "s1", "roomService": True}, 403),
    ({"uid": "p1", "permissions": ["room_service.charges"]}, 403), ({"uid": "d1", "permissions": ["bookings.manage"]}, 200),
])
def test_only_booking_staff_may_change_requests(change, store, claims, status):
    assert change({"bookingId": "b1", "request": "Extra bed", "add": True}, claims)[0] == status
    assert saved(store) == (["Extra bed"] if status == 200 else None)


# --- Xenia --------------------------------------------------------------------------------------------------------

@pytest.fixture
def tool(store):
    tools = {f.__name__: f for f in make_tools(ToolContext("u1", "c1", "m1", db_factory=lambda: Db(store)))}
    with patch.object(firestore, "transactional", retrying):
        yield tools["update_room_request"]


def test_xenia_adds_and_removes_a_request_on_the_guests_own_booking(tool, store):
    assert tool("tb-aaaaaa", "Extra bed")["roomRequests"] == ["Extra bed"]
    assert saved(store) == ["Extra bed"]
    assert tool("TB-AAAAAA", "extra bed", remove=True)["roomRequests"] == []
    assert saved(store) == []


def test_xenia_cannot_touch_another_guests_booking(tool, store):
    assert "error" in tool("TB-BBBBBB", "Extra bed")
    assert saved(store, "bookings/other") is None


def test_xenia_is_told_what_is_saved_when_a_removal_matches_nothing(tool, store):
    store.docs[BOOKING]["roomRequests"] = ["Extra bed"]
    assert "Extra bed" in tool("TB-AAAAAA", "the rollaway", remove=True)["error"]
    assert saved(store) == ["Extra bed"]


@pytest.mark.parametrize("text", ["my card number is 4242", "call 0771234567", "", "x" * 81])
def test_xenia_cannot_save_secrets_phone_numbers_or_long_text(tool, store, text):
    assert "error" in tool("TB-AAAAAA", text)
    assert saved(store) is None


def test_xenia_cannot_change_a_finished_stay(tool, store):
    store.docs[BOOKING]["status"] = "checked_out"
    assert "error" in tool("TB-AAAAAA", "Extra bed")
    assert saved(store) is None
