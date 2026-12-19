from unittest.mock import MagicMock, patch

import flask
import pytest
from werkzeug.test import EnvironBuilder

import main
from core.errors import SignupError
from core.http import client_ip
from users import service, validation

app = flask.Flask(__name__)

VALID = {"name": " Nimal ", "phone": "+94 77 123 4567", "email": "Nimal@Example.com", "password": "correct-horse"}


@pytest.fixture(autouse=True)
def reset_rate_limit():
    service.signup_rate_limiter.reset()


def call(builder: EnvironBuilder) -> flask.Response:
    with app.request_context(builder.get_environ()):
        return main.register(flask.request)


def post(body, forwarded_for="203.0.113.9") -> flask.Response:
    return call(EnvironBuilder(method="POST", path="/", json=body, headers={"X-Forwarded-For": forwarded_for}))


def test_validate_cleans_input():
    assert validation.validate_signup(VALID) == {
        "name": "Nimal",
        "phone": "+94 77 123 4567",
        "email": "nimal@example.com",
        "password": "correct-horse",
        "invite": "",
        "staffInvite": "",
    }


@pytest.mark.parametrize("change", [
    {"name": ""}, {"name": "x" * 81}, {"name": 5},
    {"phone": "abc12345"}, {"phone": "123"},
    {"email": "not-an-email"}, {"email": "a@b"},
    {"password": "short"}, {"password": "x" * 129}, {"password": None},
    {"invite": "x" * 65}, {"invite": 5}, {"invite": "abc", "phone": ""},
])
def test_validate_rejects_bad_input(change):
    with pytest.raises(SignupError) as error:
        validation.validate_signup({**VALID, **change})
    assert error.value.status == 400


def test_validate_rejects_non_object():
    with pytest.raises(SignupError):
        validation.validate_signup(["not", "a", "dict"])


def test_phone_is_optional():
    assert validation.validate_signup({**VALID, "phone": ""})["phone"] == ""


def test_client_ip_uses_last_entry_so_it_cannot_be_faked():
    assert client_ip("1.2.3.4, 203.0.113.9") == "203.0.113.9"
    assert client_ip(None) == "unknown"


def test_rate_limit_per_ip_and_window():
    for _ in range(service.MAX_PER_IP):
        service.check_rate_limit("a", now=1000)
    with pytest.raises(SignupError) as error:
        service.check_rate_limit("a", now=1001)
    assert error.value.status == 429
    service.check_rate_limit("b", now=1001)
    service.check_rate_limit("a", now=1000 + service.WINDOW_SECONDS + 1)


def test_rate_limit_total():
    for i in range(service.MAX_TOTAL):
        service.check_rate_limit(f"ip-{i}", now=1000)
    with pytest.raises(SignupError):
        service.check_rate_limit("new-ip", now=1000)


@patch("repositories.users_repo.firestore")
@patch("users.service.firestore")
@patch("users.service.auth.create_user")
def test_register_creates_account_and_profile(create_user, service_fs, repo_fs):
    create_user.return_value = MagicMock(uid="uid-1")
    response = post(VALID)
    assert response.status_code == 201
    create_user.assert_called_once_with(email="nimal@example.com", password="correct-horse", display_name="Nimal")
    db = service_fs.client()
    db.collection("users").document.assert_any_call("uid-1")
    batch = db.batch()
    profile_call, conversation_call = batch.set.call_args_list
    assert profile_call.args[1] == {
        "name": "Nimal",
        "phone": "+94 77 123 4567",
        "created_at": repo_fs.SERVER_TIMESTAMP,
    }
    assert conversation_call.args[1]["uid"] == "uid-1"
    assert conversation_call.args[1]["messageCount"] == 0
    batch.commit.assert_called_once()


@patch("users.service.auth.create_user")
def test_register_rejects_bad_input_without_creating(create_user):
    assert post({**VALID, "password": "short"}).status_code == 400
    create_user.assert_not_called()


@patch("users.service.firestore")
@patch("users.service.auth.create_user")
def test_register_reports_existing_email(create_user, firestore):
    create_user.side_effect = service.auth.EmailAlreadyExistsError("exists", None, None)
    assert post(VALID).status_code == 409


@patch("users.service.auth.delete_user")
@patch("users.service.firestore")
@patch("users.service.auth.create_user")
def test_register_removes_account_when_profile_fails(create_user, firestore, delete_user):
    create_user.return_value = MagicMock(uid="uid-1")
    firestore.client().batch().commit.side_effect = RuntimeError("firestore down")
    response = post(VALID)
    assert response.status_code == 500
    assert "firestore down" not in response.get_data(as_text=True)
    delete_user.assert_called_once_with("uid-1")


@patch("users.service.firestore")
@patch("users.service.auth.create_user")
def test_register_is_rate_limited(create_user, firestore):
    create_user.return_value = MagicMock(uid="uid-1")
    for _ in range(service.MAX_PER_IP):
        assert post(VALID).status_code == 201
    assert post(VALID).status_code == 429
    assert post(VALID, forwarded_for="9.9.9.9, 203.0.113.9").status_code == 429


def test_register_rejects_get_and_large_bodies():
    assert call(EnvironBuilder(method="GET", path="/")).status_code == 405
    assert post({**VALID, "name": "x" * 5000}).status_code == 413


@patch("users.register.firestore")
@patch("users.register.signup_links.redeem")
@patch("users.service.auth.create_user")
def test_register_with_an_invite_adds_a_login_to_the_whatsapp_account(create_user, redeem, firestore):
    assert post({**VALID, "invite": "tok"}).status_code == 201
    redeem.assert_called_once()
    assert redeem.call_args.args[1] == "tok" and redeem.call_args.args[2]["phone"] == "+94 77 123 4567"
    create_user.assert_not_called()
