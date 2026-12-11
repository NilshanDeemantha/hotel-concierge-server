"""Guest chat validation and high-level conversation message operations."""

from firebase_admin import firestore

from concierge.constants import UNARCHIVED
from core.config import CHAT_HISTORY_LIMIT, MAX_MESSAGE_CHARS
from core.enums import Collection, MessageRole
from core.errors import ChatError
from repositories import messages_repo


def validate_text(data: object) -> str:
    """Validates a guest or staff message payload, returning trimmed non-empty text."""
    text = data.get("text") if isinstance(data, dict) else None
    if not isinstance(text, str) or not text.strip():
        raise ChatError(400, "Type a message first.")
    cleaned = text.strip()
    if len(cleaned) > MAX_MESSAGE_CHARS:
        raise ChatError(400, f"Keep messages under {MAX_MESSAGE_CHARS} characters.")
    return cleaned


def reply_id(message_id: str) -> str:
    """Deterministic document ID for Xenia's reply so a repeated task cannot answer twice."""
    return f"{message_id}-reply"


def set_typing(conversation_ref, typing: bool) -> None:
    conversation_ref.update({"typing": typing})


def add_user_message(uid: str, text: str, voice: dict | None = None) -> dict[str, str]:
    """Saves a guest's message (and its voice note, if any) in their conversation, reactivating it if archived."""
    db = firestore.client()
    conversation_ref = messages_repo.ensure_conversation_ref(db, uid)
    message_id = messages_repo.append_message(
        db,
        conversation_ref,
        uid=uid,
        role=MessageRole.USER,
        content=text,
        extra_message_fields={"voice": voice} if voice else None,
        extra_conversation_fields=UNARCHIVED,
    )
    return {"messageId": message_id, "conversationId": conversation_ref.id}


def recent_messages(conversation_id: str, limit: int = CHAT_HISTORY_LIMIT) -> list[dict]:
    """Returns the latest messages of a conversation in chronological order. Never raises."""
    try:
        return messages_repo.fetch_recent_messages(firestore.client(), conversation_id, limit=limit)
    except Exception:
        print("recent_messages: could not load conversation history")
        return []


def set_payment_status(booking_id: str, status: str) -> None:
    """Marks every payment-link message of `booking_id` as `paid` or `closed`. Never raises."""
    try:
        messages_repo.update_payment_message_status(firestore.client(), booking_id, status)
    except Exception:
        print(f"could not mark the payment messages of booking {booking_id} as {status}")


def save_notice(conversation_id: str, uid: str, doc_id: str, text: str, *, db=None, **extra) -> None:
    """Idempotently writes a deterministic assistant notice (payment link, receipt, menu, dining, reminders)."""
    client = db if db is not None else firestore.client()
    conversation_ref = client.collection(Collection.CONVERSATIONS).document(conversation_id)
    messages_repo.append_message(
        client,
        conversation_ref,
        uid=uid,
        role=MessageRole.ASSISTANT,
        content=text,
        doc_id=doc_id,
        create_only=True,
        extra_message_fields=extra or None,
    )


def save_reply(
    message: dict,
    message_id: str,
    text: str,
    doc_id: str | None = None,
    images: list[str] | None = None,
) -> None:
    """Idempotently writes Xenia's reply and clears the conversation's typing indicator."""
    db = firestore.client()
    conversation_ref = db.collection(Collection.CONVERSATIONS).document(message["conversationId"])
    messages_repo.append_message(
        db,
        conversation_ref,
        uid=message["uid"],
        role=MessageRole.ASSISTANT,
        content=text,
        doc_id=doc_id or reply_id(message_id),
        create_only=True,
        extra_message_fields={"images": images} if images else None,
        extra_conversation_fields={"typing": False},
    )
