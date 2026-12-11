"""Sends Xenia's and staff messages of a WhatsApp conversation to the guest's WhatsApp, in order."""

import traceback

from firebase_admin import firestore

from core.enums import Collection, MessageChannel, MessageRole
from repositories import messages_repo
from users import signup_links
from whatsapp import client
from whatsapp.constants import (
    BUTTON_FALLBACK_BODY,
    INVITE_BUTTON,
    MAX_BUTTON_BODY_CHARS,
    MAX_TEXT_CHARS,
    PAY_BUTTON,
    SEND_LOOKBACK,
)


def _text(body: str) -> dict:
    return {"type": "text", "text": {"body": body[:MAX_TEXT_CHARS]}}


def _button(body: str, label: str, url: str) -> list[dict]:
    """A link button; a body too long for a button message goes first as plain text."""
    lead = [] if len(body) <= MAX_BUTTON_BODY_CHARS else [_text(body)]
    shown = body if not lead else BUTTON_FALLBACK_BODY
    return [*lead, {
        "type": "interactive",
        "interactive": {
            "type": "cta_url",
            "body": {"text": shown},
            "action": {"name": "cta_url", "parameters": {"display_text": label, "url": url}},
        },
    }]


def payloads(message: dict, invite_url: str | None = None) -> list[dict]:
    """Turns one chat message into Cloud API messages: a Pay now or Create login button, or text then photos or a PDF."""
    body = (message.get("content") or "").replace("**", "*")  # WhatsApp bold is a single asterisk.
    if invite_url:
        return _button(body, INVITE_BUTTON, invite_url)
    payment = message.get("payment") or {}
    if payment.get("url"):
        return _button(body, PAY_BUTTON, payment["url"])
    photos = [{"type": "image", "image": {"link": url}} for url in message.get("images") or []]
    document = message.get("document") or {}
    files = [
        {"type": "document", "document": {"link": document["url"], "filename": document.get("name", "")}}
    ] if document.get("url") else []
    return ([_text(body)] if body else []) + photos + files


def should_send(message: dict, whatsapp: dict) -> bool:
    """Xenia or staff messages not sent yet, written while the chat was open or marked as a WhatsApp reply."""
    if message.get("role") == MessageRole.USER or "whatsapp" in message:
        return False
    if message.get("channel") == MessageChannel.WHATSAPP:
        return True
    closed_at = whatsapp.get("closedAt")
    created_at = message.get("createdAt")
    return closed_at is None or (created_at is not None and created_at <= closed_at)


def _deliver(db, ref, message: dict, whatsapp: dict) -> None:
    try:
        invite = (
            signup_links.issue(db, message["uid"], whatsapp["waId"], whatsapp.get("inviteUntil"))
            if message.get("signupInvite")
            else None
        )
        ids = [client.send(whatsapp["waId"], payload) for payload in payloads(message, invite)]
        result = {"id": ids[0] if ids else "", "sentAt": firestore.SERVER_TIMESTAMP}
    except Exception as err:
        print(f"whatsapp: could not send message {ref.id}")
        traceback.print_exc()
        result = {"error": str(err)[:300]}
    ref.update({"channel": MessageChannel.WHATSAPP.value, "whatsapp": result})


def flush(db, conversation_id: str) -> int:
    """Sends every unsent message of a WhatsApp conversation, oldest first, and returns how many it sent.
    shortcut: relies on max_instances=1 and one request at a time so two passes never send the same message;
    claim each message in a transaction before raising either."""
    conversation = db.collection(Collection.CONVERSATIONS).document(conversation_id).get().to_dict() or {}
    whatsapp = conversation.get("whatsapp")
    if not whatsapp:
        return 0
    sent = 0
    for snap in messages_repo.recent_snapshots(db, conversation_id, SEND_LOOKBACK):
        message = snap.to_dict() or {}
        if should_send(message, whatsapp):
            _deliver(db, snap.reference, message, whatsapp)
            sent += 1
    return sent
