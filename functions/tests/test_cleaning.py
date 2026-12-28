"""Room cleaning submissions (checklist + video) and their admin review, through the real endpoints."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import flask
import pytest
from firebase_admin import auth, firestore
from werkzeug.test import EnvironBuilder

import main
from cleaning.constants import MAX_VIDEO_BYTES
from core.enums import CleaningTask
from fakes import Db, Store, retrying

app = flask.Flask(__name__)
VIDEO_ID = "0f8fad5b-d9cb-469f-a165-70867728950e"
RECORD = f"roomCleanings/{VIDEO_ID}"
STAFF = {"uid": "s1", "name": "Sam Staff", "email": "sam@example.com", "roomService": True}
ADMIN = {"uid": "a1", "name": "Ada Admin", "admin": True}
ASSIGNMENT = "cleaningAssignments/r1"
SENT_AT = datetime(2026, 12, 28, 9, 0, tzinfo=timezone.utc)


def valid_body(**changes):
    return {"roomId": "r1", "videoId": VIDEO_ID, "checklist": CleaningTask.value_list(), "durationSeconds": 45, **changes}


@pytest.fixture
def store():
    store = Store()
    store.put("rooms/r1", {"number": "201", "name": "Sea Breeze", "active": True})
    store.put("rooms/r2", {"number": "202", "name": "Palm", "active": True})
    store.put("rooms/closed", {"number": "203", "name": "Closed", "active": False})
    return store


@pytest.fixture
def bucket():
    bucket = MagicMock()
    bucket.get_blob.return_value = MagicMock(content_type="video/mp4", size=8_000_000)
    return bucket


@pytest.fixture
def post(store, bucket):
    """Calls an endpoint as `claims` (None = not signed in) and returns (status, body)."""
    def call(name, body, claims=STAFF):
        headers = {"Authorization": "Bearer good"} if claims else {}
        builder = EnvironBuilder(method="POST", path="/", json=body, headers=headers)
        with patch("core.http.auth.verify_id_token", return_value=claims), \
                patch("cleaning.service.storage.bucket", return_value=bucket), \
                patch.object(firestore, "client", lambda: Db(store)), \
                patch.object(firestore, "transactional", retrying), \
                app.request_context(builder.get_environ()):
            response = getattr(main, name)(flask.request)
        return response.status_code, response.get_json()
    return call


# --- submitting -------------------------------------------------------------------------------------------------

def test_a_finished_cleaning_is_saved_with_the_servers_identity_and_time(post, store, bucket):
    status, body = post("submit_cleaning", valid_body(submittedBy="someone-else", submittedAt="2020-01-01"))
    assert (status, body) == (201, {"cleaningId": VIDEO_ID})
    bucket.get_blob.assert_called_once_with(f"cleaning/s1/{VIDEO_ID}")  # only ever the caller's own folder
    assert store.docs[RECORD] == {
        "roomId": "r1", "roomNumber": "201", "roomName": "Sea Breeze",
        "checklist": CleaningTask.value_list(),
        "videoPath": f"cleaning/s1/{VIDEO_ID}", "durationSeconds": 45,
        "status": "submitted",
        "submittedBy": "s1", "submittedByName": "Sam Staff", "submittedAt": firestore.SERVER_TIMESTAMP,
    }


@pytest.mark.parametrize("seconds, status", [(29, 400), (30, 201), (120, 201), (121, 400)])
def test_the_video_must_last_30_seconds_to_2_minutes(post, store, seconds, status):
    assert post("submit_cleaning", valid_body(durationSeconds=seconds))[0] == status
    assert (RECORD in store.docs) is (status == 201)


@pytest.mark.parametrize("seconds", [None, "45", True, 45.5, -45])
def test_a_video_length_that_is_not_a_whole_number_is_refused(post, store, seconds):
    assert post("submit_cleaning", valid_body(durationSeconds=seconds))[0] == 400
    assert RECORD not in store.docs


@pytest.mark.parametrize("checklist", [
    None, [], "bed", CleaningTask.value_list()[:-1], CleaningTask.value_list() + ["extra"],
    [CleaningTask.value_list()[0]] * len(CleaningTask), [{"bed": True}],
])
def test_every_checklist_item_must_be_ticked(post, store, checklist):
    assert post("submit_cleaning", valid_body(checklist=checklist))[0] == 400
    assert RECORD not in store.docs


@pytest.mark.parametrize("blob", [
    None,
    MagicMock(content_type="image/png", size=1000),
    MagicMock(content_type=None, size=1000),
    MagicMock(content_type="video/mp4", size=0),
    MagicMock(content_type="video/mp4", size=MAX_VIDEO_BYTES + 1),
])
def test_the_uploaded_file_must_exist_and_be_a_video_within_the_size_limit(post, store, bucket, blob):
    bucket.get_blob.return_value = blob
    assert post("submit_cleaning", valid_body())[0] == 400
    assert RECORD not in store.docs


@pytest.mark.parametrize("video_id", [None, 5, "", "../s2/" + VIDEO_ID, "a/b", VIDEO_ID + "\n", VIDEO_ID.upper()])
def test_a_video_id_cannot_point_at_another_file(post, store, bucket, video_id):
    assert post("submit_cleaning", valid_body(videoId=video_id))[0] == 400
    bucket.get_blob.assert_not_called()


@pytest.mark.parametrize("room_id, status", [(None, 400), ("", 400), ("a/b", 400), ("nope", 404), ("closed", 404)])
def test_the_room_must_be_an_active_room(post, store, room_id, status):
    assert post("submit_cleaning", valid_body(roomId=room_id))[0] == status
    assert RECORD not in store.docs


@pytest.mark.parametrize("claims, status", [
    (None, 401),
    ({"uid": "g1"}, 403),
    ({"uid": "k1", "restaurant": True}, 403),
    ({"uid": "p1", "permissions": ["bookings.manage"]}, 403),
    ({"uid": "p2", "permissions": ["room_service.charges"]}, 201),
    (ADMIN, 201),
])
def test_only_room_service_staff_may_submit(post, store, claims, status):
    assert post("submit_cleaning", valid_body(), claims)[0] == status
    assert (RECORD in store.docs) is (status == 201)


def test_sending_the_same_submission_again_changes_nothing(post, store):
    post("submit_cleaning", valid_body())
    before = dict(store.docs[RECORD])
    assert post("submit_cleaning", valid_body(durationSeconds=60)) == (201, {"cleaningId": VIDEO_ID})
    assert store.docs[RECORD] == before


def test_one_video_cannot_be_used_twice(post, store):
    post("submit_cleaning", valid_body())
    assert post("submit_cleaning", valid_body(roomId="r2"))[0] == 409                   # for another room
    assert post("submit_cleaning", valid_body(), {**STAFF, "uid": "s2"})[0] == 409      # by another person
    store.docs[RECORD]["status"] = "sent_back"
    assert post("submit_cleaning", valid_body())[0] == 409                              # after it was sent back
    assert store.docs[RECORD]["roomId"] == "r1" and store.docs[RECORD]["submittedBy"] == "s1"


# --- reviewing --------------------------------------------------------------------------------------------------

@pytest.fixture
def submitted(post, store):
    post("submit_cleaning", valid_body())
    return dict(store.docs[RECORD])


@pytest.mark.parametrize("body, status, note", [
    ({"approved": True}, "approved", ""),
    ({"approved": False, "note": "  Bathroom floor is wet. "}, "sent_back", "Bathroom floor is wet."),
])
def test_an_admin_approves_or_sends_back(post, store, submitted, body, status, note):
    assert post("admin_review_cleaning", {"cleaningId": VIDEO_ID, **body}, ADMIN) == (
        200, {"cleaningId": VIDEO_ID, "status": status})
    assert store.docs[RECORD] == {
        **submitted, "status": status, "reviewNote": note,
        "reviewedBy": "a1", "reviewedByName": "Ada Admin", "reviewedAt": firestore.SERVER_TIMESTAMP,
    }


@pytest.mark.parametrize("body, status", [
    ({"cleaningId": VIDEO_ID}, 400),
    ({"cleaningId": VIDEO_ID, "approved": "yes"}, 400),
    ({"cleaningId": VIDEO_ID, "approved": False}, 400),                       # staff must be told what to fix
    ({"cleaningId": VIDEO_ID, "approved": False, "note": "  "}, 400),
    ({"cleaningId": VIDEO_ID, "approved": False, "note": "x" * 301}, 400),
    ({"cleaningId": "a/b", "approved": True}, 400),
    ({"cleaningId": VIDEO_ID.replace("0", "1"), "approved": True}, 404),
])
def test_a_bad_review_is_refused(post, store, submitted, body, status):
    assert post("admin_review_cleaning", body, ADMIN)[0] == status
    assert store.docs[RECORD] == submitted


def test_a_cleaning_is_reviewed_once(post, store, submitted):
    post("admin_review_cleaning", {"cleaningId": VIDEO_ID, "approved": True}, ADMIN)
    assert post("admin_review_cleaning", {"cleaningId": VIDEO_ID, "approved": False, "note": "x"}, ADMIN)[0] == 409
    assert store.docs[RECORD]["status"] == "approved"


@pytest.mark.parametrize("claims", [STAFF, {"uid": "p1", "permissions": ["room_service.charges", "rooms.manage"]}])
def test_staff_cannot_review_their_own_work(post, store, submitted, claims):
    assert post("admin_review_cleaning", {"cleaningId": VIDEO_ID, "approved": True}, claims)[0] == 403
    assert store.docs[RECORD] == submitted


# --- assigning rooms --------------------------------------------------------------------------------------------

ACCOUNTS = {
    "s1": MagicMock(uid="s1", display_name="Sam Staff", email="sam@example.com", disabled=False,
                    custom_claims={"roomService": True}),
    "p1": MagicMock(uid="p1", display_name=None, email="pat@example.com", disabled=False,
                    custom_claims={"permissions": ["room_service.charges"]}),
    "left": MagicMock(uid="left", display_name="Lee Left", email="lee@example.com", disabled=True,
                      custom_claims={"roomService": True}),
    "k1": MagicMock(uid="k1", display_name="Kim Kitchen", email="kim@example.com", disabled=False,
                    custom_claims={"restaurant": True}),
    "g1": MagicMock(uid="g1", display_name="Gail Guest", email="gail@example.com", disabled=False, custom_claims=None),
}


@pytest.fixture
def assign(post):
    def get_user(uid):
        if uid not in ACCOUNTS:
            raise auth.UserNotFoundError("no such user")
        return ACCOUNTS[uid]

    def call(uid, room_id="r1", claims=ADMIN):
        with patch.object(auth, "get_user", get_user):
            return post("admin_assign_cleaning", {"roomId": room_id, "uid": uid}, claims)
    return call


@pytest.mark.parametrize("uid, name", [("s1", "Sam Staff"), ("p1", "pat@example.com")])
def test_an_admin_assigns_a_room_to_room_service_staff(assign, store, uid, name):
    assert assign(uid) == (200, {"roomId": "r1", "uid": uid})
    assert store.docs[ASSIGNMENT] == {
        "uid": uid, "name": name, "assignedBy": "a1", "assignedAt": firestore.SERVER_TIMESTAMP,
    }


def test_a_room_can_be_given_to_someone_else_or_to_nobody(assign, store):
    assign("s1")
    assign("p1")
    assert store.docs[ASSIGNMENT]["uid"] == "p1"
    assert assign(None) == (200, {"roomId": "r1", "uid": None})
    assert ASSIGNMENT not in store.docs
    assert assign(None)[0] == 200  # already nobody


@pytest.mark.parametrize("uid, status", [
    ("nope", 400), ("left", 400), ("k1", 400), ("g1", 400), ("", 400), (5, 400), (["s1"], 400), ("x" * 129, 400),
])
def test_a_room_cannot_go_to_someone_who_is_not_room_service(assign, store, uid, status):
    assert assign(uid)[0] == status
    assert ASSIGNMENT not in store.docs


def test_who_to_assign_must_be_said(post, store):
    assert post("admin_assign_cleaning", {"roomId": "r1"}, ADMIN)[0] == 400


@pytest.mark.parametrize("room_id, status", [(None, 400), ("a/b", 400), ("nope", 404), ("closed", 404)])
def test_only_an_active_room_can_be_assigned(assign, store, room_id, status):
    assert assign("s1", room_id)[0] == status
    assert not [path for path in store.docs if path.startswith("cleaningAssignments/")]


@pytest.mark.parametrize("claims, status", [
    (None, 401), (STAFF, 403), ({"uid": "p1", "permissions": ["room_service.charges", "rooms.manage"]}, 403),
])
def test_only_an_admin_may_assign(assign, store, claims, status):
    assert assign("s1", claims=claims)[0] == status
    assert ASSIGNMENT not in store.docs


@pytest.mark.parametrize("assigned_at, review, kept", [
    (SENT_AT - timedelta(hours=1), {"approved": True}, False),                       # the cleaning it was for is done
    (SENT_AT - timedelta(hours=1), {"approved": False, "note": "Floor"}, True),      # same person cleans it again
    (SENT_AT + timedelta(minutes=5), {"approved": True}, True),                      # already meant for the next one
])
def test_an_assignment_ends_when_its_cleaning_is_approved(post, store, submitted, assigned_at, review, kept):
    store.docs[RECORD]["submittedAt"] = SENT_AT
    store.put(ASSIGNMENT, {"uid": "s1", "name": "Sam Staff", "assignedAt": assigned_at})
    store.put("cleaningAssignments/r2", {"uid": "s1", "name": "Sam Staff", "assignedAt": assigned_at})
    assert post("admin_review_cleaning", {"cleaningId": VIDEO_ID, **review}, ADMIN)[0] == 200
    assert (ASSIGNMENT in store.docs) is kept
    assert "cleaningAssignments/r2" in store.docs


def test_anyone_in_room_service_may_clean_an_assigned_room(post, store):
    store.put(ASSIGNMENT, {"uid": "someone-else", "name": "Ann", "assignedAt": SENT_AT})
    assert post("submit_cleaning", valid_body())[0] == 201
    assert store.docs[RECORD]["submittedBy"] == "s1"
