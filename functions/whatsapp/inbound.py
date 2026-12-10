"""Incoming WhatsApp webhook: signature check, and saving each guest message like a website chat message."""

import hashlib
import hmac

from google.api_core.exceptions import AlreadyExists

from concierge.constants import UNARCHIVED
from concierge.handlers.answer_message import enqueue_answer
from core.config import MAX_MESSAGE_CHARS
from core.enums import MessageChannel, MessageRole
from repositories import messages_repo
from utils.rate_limit import SlidingWindowRateLimiter
from utils.text_utils import stable_sha1_id
from whatsapp import guests
from whatsapp.constants import (
    INVITE_AGAIN_TEXT,
    LOGIN_TEXT,
    MAX_MESSAGES_PER_NUMBER,
    MAX_MESSAGES_TOTAL,
    NON_TEXT_CONTENT,
    RATE_WINDOW_SECONDS,
    TEXT_ONLY_REPLY,
)

# In-memory sliding window is acceptable while Cloud Functions max_instances=1.
rate_limiter = SlidingWindowRateLimiter(
    window_seconds=RATE_WINDOW_SECONDS,
    max_per_key=MAX_MESSAGES_PER_NUMBER,
    max_total=MAX_MESSAGES_TOTAL,
)


def valid_signature(raw_body: bytes, header: str, app_secret: str) -> bool:
    """Checks Meta's `X-Hub-Signature-256` (HMAC-SHA256 of the raw body with the app secret)."""
    expected = "sha256=" + hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return bool(app_secret) and hmac.compare_digest(expected, header or "")


def message_doc_id(wa_message_id: str) -> str:
    """Stable chat message id for a WhatsApp message, so Meta's repeated deliveries are saved once."""
    return f"wa-{stable_sha1_id(wa_message_id)}"


def handle_payload(db, payload: dict, phone_number_id: str) -> None:
    """Processes every guest message in a webhook payload sent to our number; logs failed deliveries."""
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            if (value.get("metadata") or {}).get("phone_number_id") != phone_number_id:
                continue
            for status in value.get("statuses") or []:
                if status.get("status") == "failed":
                    print(f"whatsapp delivery failed: {status.get('errors')}")
            names = {contact.get("wa_id"): (contact.get("profile") or {}).get("name", "") for contact in value.get("contacts") or []}
            for message in value.get("messages") or []:
                receive(db, message, names.get(message.get("from"), ""))


def receive(db, message: dict, profile_name: str) -> None:
    """Saves one guest message, then queues Xenia, or answers with a fixed reply when the chat is closed."""
    wa_id = str(message.get("from") or "")
    if not wa_id.isdigit() or not message.get("id"):
        return
    if not rate_limiter.allow(wa_id):
        print("whatsapp: message dropped by the rate limit")
        return
    guest = guests.find_or_create_guest(db, wa_id, profile_name)
    if guest is None:
        return

    kind = message.get("type") or "unknown"
    text = ((message.get("text") or {}).get("body") or "").strip()[:MAX_MESSAGE_CHARS] if kind == "text" else ""
    doc_id = message_doc_id(message["id"])
    try:
        messages_repo.append_message(
            db,
            guest["conversation_ref"],
            uid=guest["uid"],
            role=MessageRole.USER,
            content=text or NON_TEXT_CONTENT.format(kind=kind),
            doc_id=doc_id,
            create_only=True,
            extra_message_fields={"channel": MessageChannel.WHATSAPP.value, "whatsapp": {"id": message["id"]}},
            extra_conversation_fields=UNARCHIVED,
        )
    except AlreadyExists:
        return  # Meta delivered the same message again.

    if guest["whatsapp"].get("closedAt"):
        if guest["registered"]:
            guests.save_reply(guest, doc_id, LOGIN_TEXT)
        else:
            guests.save_reply(guest, doc_id, INVITE_AGAIN_TEXT, signup_invite=True)
    elif not text:
        guests.save_reply(guest, doc_id, TEXT_ONLY_REPLY)
    else:
        enqueue_answer(doc_id)
