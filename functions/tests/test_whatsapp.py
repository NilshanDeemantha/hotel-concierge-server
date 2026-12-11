import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import flask
import pytest
from firebase_admin import firestore
from werkzeug.test import EnvironBuilder

import main
from core.errors import SignupError
from fakes import Db, Ref, Snap, Store
from users import signup_links
from whatsapp import guests, inbound, outbound
from whatsapp.constants import INVITE_AGAIN_TEXT, INVITE_TEXT, LOGIN_TEXT, TEXT_ONLY_REPLY

app = flask.Flask(__name__)
NOW = datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def reset_rate_limit():
    inbound.rate_limiter.reset()


def signed(body: bytes, secret: str = "app-secret") -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


# --- webhook endpoint -------------------------------------------------------------------------------------------

def call_webhook(builder: EnvironBuilder) -> flask.Response:
    with app.request_context(builder.get_environ()):
        return main.whatsapp_webhook(flask.request)


@pytest.fixture
def secrets(monkeypatch):
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "verify-me")
    monkeypatch.setenv("WHATSAPP_APP_SECRET", "app-secret")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "555")


def test_webhook_answers_metas_verification_only_with_the_right_token(secrets):
    ok = call_webhook(EnvironBuilder(method="GET", query_string={
        "hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "1158201444"}))
    assert ok.status_code == 200 and ok.get_data(as_text=True) == "1158201444"
    wrong = call_webhook(EnvironBuilder(method="GET", query_string={
        "hub.mode": "subscribe", "hub.verify_token": "guess", "hub.challenge": "1"}))
    assert wrong.status_code == 403


@patch("whatsapp.handlers.firestore")
@patch("whatsapp.handlers.inbound.handle_payload")
def test_webhook_processes_only_correctly_signed_posts(handle, fs, secrets):
    body = json.dumps({"entry": []}).encode()
    bad = call_webhook(EnvironBuilder(method="POST", data=body, headers={"X-Hub-Signature-256": signed(body, "other")}))
    assert bad.status_code == 401
    handle.assert_not_called()
    good = call_webhook(EnvironBuilder(method="POST", data=body, headers={"X-Hub-Signature-256": signed(body)}))
    assert good.status_code == 200
    handle.assert_called_once_with(fs.client(), {"entry": []}, "555")


def test_signature_check_refuses_an_empty_secret():
    assert inbound.valid_signature(b"{}", signed(b"{}"), "app-secret")
    assert not inbound.valid_signature(b"{}", signed(b"{}", ""), "")


# --- incoming messages ------------------------------------------------------------------------------------------

def guest_in(store, closed=False, registered=False):
    store.put("conversations/c1", {"uid": "u1", "messageCount": 0})
    whatsapp = {"waId": "94774249582", "closedAt": NOW if closed else None}
    return {"uid": "u1", "conversation_ref": Ref(store, "conversations/c1"), "whatsapp": whatsapp, "registered": registered}


def wa_message(text="Do you have a room on 20 Dec?", kind="text", message_id="wamid.ABC"):
    message = {"from": "94774249582", "id": message_id, "type": kind}
    if kind == "text":
        message["text"] = {"body": text}
    return message


@patch("whatsapp.inbound.enqueue_answer")
@patch("whatsapp.inbound.guests.find_or_create_guest")
def test_a_guest_message_is_saved_like_a_chat_message_and_queued_for_xenia(find, enqueue):
    store = Store()
    find.return_value = guest_in(store)
    inbound.receive(Db(store), wa_message(), "Nimal")
    doc_id = inbound.message_doc_id("wamid.ABC")
    saved = store.docs[f"messages/{doc_id}"]
    assert saved["role"] == "user" and saved["content"] == "Do you have a room on 20 Dec?"
    assert saved["channel"] == "whatsapp" and saved["whatsapp"] == {"id": "wamid.ABC"}
    assert saved["conversationId"] == "c1" and saved["uid"] == "u1"
    enqueue.assert_called_once_with(doc_id)

    inbound.receive(Db(store), wa_message(), "Nimal")  # Meta delivers it again
    enqueue.assert_called_once()


@pytest.mark.parametrize("closed, registered, kind, reply, invite", [
    (True, False, "text", INVITE_AGAIN_TEXT, True),
    (True, True, "text", LOGIN_TEXT, False),
    (False, False, "image", TEXT_ONLY_REPLY, False),
])
@patch("whatsapp.guests.chat.save_notice")
@patch("whatsapp.inbound.enqueue_answer")
@patch("whatsapp.inbound.guests.find_or_create_guest")
def test_closed_chats_and_non_text_messages_get_a_fixed_reply_instead_of_xenia(
    find, enqueue, save_notice, closed, registered, kind, reply, invite
):
    store = Store()
    find.return_value = guest_in(store, closed=closed, registered=registered)
    inbound.receive(Db(store), wa_message(kind=kind), "Nimal")
    enqueue.assert_not_called()
    conversation_id, uid, doc_id, text = save_notice.call_args.args
    assert (conversation_id, uid, text) == ("c1", "u1", reply)
    assert doc_id == f"{inbound.message_doc_id('wamid.ABC')}-reply"
    assert save_notice.call_args.kwargs.get("signupInvite", False) is invite
    assert save_notice.call_args.kwargs["channel"] == "whatsapp"


@patch("whatsapp.inbound.receive")
def test_payload_handling_ignores_other_numbers_and_reads_profile_names(receive):
    payload = {"entry": [{"changes": [
        {"value": {"metadata": {"phone_number_id": "999"}, "messages": [wa_message()]}},
        {"value": {
            "metadata": {"phone_number_id": "555"},
            "contacts": [{"wa_id": "94774249582", "profile": {"name": "Nimal"}}],
            "messages": [wa_message()],
        }},
    ]}]}
    inbound.handle_payload("db", payload, "555")
    receive.assert_called_once_with("db", wa_message(), "Nimal")


@patch("whatsapp.inbound.guests.find_or_create_guest")
def test_one_number_cannot_flood_xenia(find):
    for _ in range(inbound.MAX_MESSAGES_PER_NUMBER):
        assert inbound.rate_limiter.allow("94774249582")
    inbound.receive("db", wa_message(), "Nimal")
    find.assert_not_called()


@patch("whatsapp.guests.messages_repo.ensure_conversation_ref")
@patch("whatsapp.guests.users_repo.create_user_profile_and_conversation")
@patch("whatsapp.guests.auth")
def test_the_first_message_creates_a_phone_account_and_marks_the_chat_as_whatsapp(auth, create_profile, ensure):
    store = Store()
    store.put("conversations/c1", {"uid": "u1"})
    ensure.return_value = Ref(store, "conversations/c1")
    auth.UserNotFoundError = type("UserNotFoundError", (Exception,), {})
    auth.get_user_by_phone_number.side_effect = auth.UserNotFoundError()
    auth.create_user.return_value = MagicMock(uid="u1", email=None, custom_claims=None)

    guest = guests.find_or_create_guest(Db(store), "94774249582", "  Nimal  ")
    auth.create_user.assert_called_once_with(phone_number="+94774249582", display_name="Nimal")
    create_profile.assert_called_once()
    assert guest["uid"] == "u1" and guest["registered"] is False
    assert store.docs["conversations/c1"]["whatsapp"] == {"waId": "94774249582", "closedAt": None}


@patch("whatsapp.guests.auth")
def test_staff_numbers_never_chat_as_guests(auth):
    auth.get_user_by_phone_number.return_value = MagicMock(uid="a1", custom_claims={"admin": True})
    assert guests.find_or_create_guest("db", "94770000000", "Admin") is None


# --- closing after payment --------------------------------------------------------------------------------------

BOOKING = {"bookingId": "b1", "conversationId": "c1", "uid": "u1", "checkOut": "2026-12-20"}


def test_payment_closes_a_whatsapp_chat_with_a_login_invite(monkeypatch):
    store = Store()
    store.put("conversations/c1", {"uid": "u1", "messageCount": 2, "whatsapp": {"waId": "94774249582", "closedAt": None}})
    monkeypatch.setattr(firestore, "client", lambda: Db(store))
    original_save = guests.chat.save_notice
    seen_when_saving = {}

    def save_notice(*args, **kwargs):
        seen_when_saving.update(store.docs["conversations/c1"]["whatsapp"])
        return original_save(*args, **kwargs)

    monkeypatch.setattr(guests.chat, "save_notice", save_notice)
    guests.close_after_payment(BOOKING)
    assert seen_when_saving["inviteUntil"] == "2026-12-20" and seen_when_saving["closedAt"] is None
    invite = store.docs["messages/b1-signup-invite"]
    assert invite["content"] == INVITE_TEXT and invite["signupInvite"] is True and invite["role"] == "assistant"
    whatsapp = store.docs["conversations/c1"]["whatsapp"]
    assert whatsapp["closedAt"] is firestore.SERVER_TIMESTAMP and whatsapp["inviteUntil"] == "2026-12-20"


def test_payment_leaves_website_chats_alone(monkeypatch):
    store = Store()
    store.put("conversations/c1", {"uid": "u1", "messageCount": 2})
    monkeypatch.setattr(firestore, "client", lambda: Db(store))
    guests.close_after_payment(BOOKING)
    assert "messages/b1-signup-invite" not in store.docs


def test_closing_never_breaks_the_payment_confirmation(monkeypatch):
    monkeypatch.setattr(firestore, "client", MagicMock(side_effect=RuntimeError("firestore down")))
    guests.close_after_payment(BOOKING)


@patch("payments.notices.whatsapp_guests.close_after_payment")
@patch("payments.notices.chat")
def test_the_paid_notice_closes_the_whatsapp_chat(chat, close):
    from payments import notices
    booking = {**BOOKING, "reference": "TB-1", "roomName": "Sea", "roomType": "Villa", "checkIn": "2026-12-18"}
    notices.paid(booking)
    close.assert_called_once_with(booking)


# --- outgoing messages ------------------------------------------------------------------------------------------

def test_payloads_turn_links_into_buttons_and_send_photos_after_the_text():
    assert outbound.payloads({"content": "Here is **room 101**.", "images": ["https://x/1.jpg"]}) == [
        {"type": "text", "text": {"body": "Here is *room 101*."}},
        {"type": "image", "image": {"link": "https://x/1.jpg"}},
    ]
    pay = outbound.payloads({"content": "Please pay.", "payment": {"url": "https://checkout.stripe.com/c/pay/1"}})
    assert pay[0]["interactive"]["action"]["parameters"] == {"display_text": "Pay now", "url": "https://checkout.stripe.com/c/pay/1"}
    invite = outbound.payloads({"content": "Create your login."}, "https://site/signup?invite=t")
    assert invite[0]["interactive"]["action"]["parameters"]["display_text"] == "Create login"
    menu = outbound.payloads({"content": "Here is our menu.", "document": {"url": "https://x/menu.pdf", "name": "Menu.pdf"}})
    assert menu == [
        {"type": "text", "text": {"body": "Here is our menu."}},
        {"type": "document", "document": {"link": "https://x/menu.pdf", "filename": "Menu.pdf"}},
    ]
    long = outbound.payloads({"content": "x" * 1100, "payment": {"url": "https://pay"}})
    assert long[0]["type"] == "text" and long[1]["interactive"]["body"]["text"] == "Tap the button below."


@pytest.mark.parametrize("message, expected", [
    ({"role": "user"}, False),
    ({"role": "assistant", "whatsapp": {"id": "w1"}}, False),
    ({"role": "assistant", "createdAt": NOW - timedelta(seconds=1)}, True),
    ({"role": "staff", "createdAt": NOW + timedelta(seconds=1)}, False),
    ({"role": "assistant", "createdAt": NOW + timedelta(hours=1), "channel": "whatsapp"}, True),
])
def test_only_unsent_replies_written_before_the_chat_closed_are_sent(message, expected):
    assert outbound.should_send(message, {"waId": "1", "closedAt": NOW}) is expected
    assert outbound.should_send({**message, "createdAt": NOW + timedelta(days=9)}, {"closedAt": None}) is (
        message["role"] != "user" and "whatsapp" not in message
    )


@patch("whatsapp.outbound.client.send")
@patch("whatsapp.outbound.messages_repo.recent_snapshots")
def test_flush_sends_unsent_replies_in_order_with_a_fresh_invite_link(recent, send):
    store = Store()
    store.put("conversations/c1", {"uid": "u1", "whatsapp": {"waId": "94774249582", "closedAt": None, "inviteUntil": "2026-12-20"}})
    rows = {
        "m1": {"uid": "u1", "role": "user", "content": "yes", "channel": "whatsapp", "whatsapp": {"id": "in"}},
        "m2": {"uid": "u1", "role": "assistant", "content": "Payment received."},
        "m3": {"uid": "u1", "role": "assistant", "content": INVITE_TEXT, "signupInvite": True},
        "m4": {"uid": "u1", "role": "assistant", "content": "Old", "whatsapp": {"id": "done"}},
    }
    for doc_id, row in rows.items():
        store.put(f"messages/{doc_id}", row)
    recent.return_value = [Snap(i, store.docs[f"messages/{i}"], Ref(store, f"messages/{i}")) for i in rows]
    send.side_effect = ["wamid.2", "wamid.3"]

    assert outbound.flush(Db(store), "c1") == 2
    first, second = send.call_args_list
    assert first.args == ("94774249582", {"type": "text", "text": {"body": "Payment received."}})
    url = second.args[1]["interactive"]["action"]["parameters"]["url"]
    token = url.split("invite=")[1]
    assert store.docs["messages/m2"]["whatsapp"]["id"] == "wamid.2" and store.docs["messages/m2"]["channel"] == "whatsapp"
    links = [doc for path, doc in store.docs.items() if path.startswith("signupLinks/")]
    assert len(links) == 1 and links[0]["uid"] == "u1" and links[0]["phone"] == "94774249582"
    assert f"signupLinks/{hashlib.sha256(token.encode()).hexdigest()}" in store.docs
    assert token not in json.dumps(store.docs, default=str).replace(url, "")


@patch("whatsapp.outbound.client.send", side_effect=RuntimeError("HTTP 400: outside the 24h window"))
@patch("whatsapp.outbound.messages_repo.recent_snapshots")
def test_a_refused_send_is_recorded_and_not_retried(recent, send):
    store = Store()
    store.put("conversations/c1", {"uid": "u1", "whatsapp": {"waId": "9477", "closedAt": None}})
    store.put("messages/m1", {"uid": "u1", "role": "staff", "content": "Hello"})
    recent.return_value = [Snap("m1", store.docs["messages/m1"], Ref(store, "messages/m1"))]
    outbound.flush(Db(store), "c1")
    assert "outside the 24h window" in store.docs["messages/m1"]["whatsapp"]["error"]
    recent.return_value = [Snap("m1", store.docs["messages/m1"], Ref(store, "messages/m1"))]
    assert outbound.flush(Db(store), "c1") == 0


def test_flush_ignores_website_conversations():
    store = Store()
    store.put("conversations/c1", {"uid": "u1"})
    assert outbound.flush(Db(store), "c1") == 0


@patch("whatsapp.handlers.outbound.flush")
@patch("whatsapp.handlers.firestore")
def test_the_trigger_sends_only_for_replies(fs, flush):
    from whatsapp.handlers import whatsapp_send
    send = whatsapp_send.__wrapped__
    send(MagicMock(data=MagicMock(to_dict=lambda: {"role": "user", "conversationId": "c1"})))
    flush.assert_not_called()
    send(MagicMock(data=MagicMock(to_dict=lambda: {"role": "assistant", "conversationId": "c1"})))
    flush.assert_called_once_with(fs.client(), "c1")


# --- one-time sign-up links -------------------------------------------------------------------------------------

@pytest.mark.parametrize("typed, ok", [
    ("+94 77 424 9582", True), ("0774249582", True), ("0094774249582", True), ("94774249582", True),
    ("0774249583", False), ("9582", False), ("", False),
])
def test_the_typed_phone_must_be_the_whatsapp_number(typed, ok):
    assert signup_links.same_phone("94774249582", typed) is ok


DETAILS = {"name": "Nimal", "phone": "077 424 9582", "email": "nimal@example.com", "password": "correct-horse"}


def link_in(store, **changes):
    url = signup_links.issue(Db(store), "u1", "94774249582", "2026-12-20")
    token = url.split("invite=")[1]
    path = f"signupLinks/{hashlib.sha256(token.encode()).hexdigest()}"
    store.docs[path] = {**store.docs[path], **changes}
    return token, path


@patch("users.signup_links.auth")
def test_a_valid_link_adds_email_and_password_to_the_phone_account(auth):
    store = Store()
    store.put("users/u1", {"name": "WhatsApp guest", "phone": "+94774249582"})
    token, path = link_in(store)
    auth.get_user.return_value = MagicMock(email=None)
    assert signup_links.redeem(Db(store), token, DETAILS) == "u1"
    auth.update_user.assert_called_once_with("u1", email="nimal@example.com", password="correct-horse", display_name="Nimal")
    assert store.docs["users/u1"] == {"name": "Nimal", "phone": "+94774249582"}
    assert store.docs[path]["usedAt"] is firestore.SERVER_TIMESTAMP


@pytest.mark.parametrize("changes", [
    {"usedAt": NOW},
    {"expireAt": datetime(2020, 1, 1, tzinfo=timezone.utc)},
    {"failedAttempts": 5},
])
@patch("users.signup_links.auth")
def test_used_expired_or_locked_links_are_refused(auth, changes):
    store = Store()
    token, _ = link_in(store, **changes)
    with pytest.raises(SignupError) as error:
        signup_links.redeem(Db(store), token, DETAILS)
    assert error.value.status == 410
    auth.update_user.assert_not_called()


@patch("users.signup_links.auth")
def test_a_wrong_phone_counts_as_a_failed_attempt(auth):
    store = Store()
    token, path = link_in(store)
    with pytest.raises(SignupError) as error:
        signup_links.redeem(Db(store), token, {**DETAILS, "phone": "+44 7700 900123"})
    assert error.value.status == 400
    assert isinstance(store.docs[path]["failedAttempts"], firestore.Increment)
    auth.update_user.assert_not_called()


@patch("users.signup_links.auth")
def test_an_account_that_already_has_a_login_is_not_changed(auth):
    store = Store()
    token, _ = link_in(store)
    auth.get_user.return_value = MagicMock(email="old@example.com")
    with pytest.raises(SignupError) as error:
        signup_links.redeem(Db(store), token, DETAILS)
    assert error.value.status == 409
    auth.update_user.assert_not_called()


def test_links_last_until_check_out_but_at_least_a_day():
    later = signup_links._expiry("2099-01-02")
    assert later.date().isoformat() == "2099-01-02"
    soon = signup_links._expiry("2020-01-01")
    assert soon > datetime.now(timezone.utc) + timedelta(hours=23)
