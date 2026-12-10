"""Firestore persistence for `conversations` and `messages` collections."""

from datetime import datetime

from firebase_admin import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from core.config import CHAT_HISTORY_LIMIT, CHAT_RETENTION
from core.enums import Collection, MessageRole
from utils.datetime_utils import utc_now


def chat_expire_at() -> datetime:
    """Computes the Firestore TTL expiry timestamp for active conversations and messages."""
    return utc_now() + CHAT_RETENTION


def conversation_fields(uid: str) -> dict:
    """Initial fields for a guest's conversation document."""
    return {
        "uid": uid,
        "createdAt": firestore.SERVER_TIMESTAMP,
        "updatedAt": firestore.SERVER_TIMESTAMP,
        "messageCount": 0,
        "expireAt": chat_expire_at(),
    }


def ensure_conversation_ref(db, uid: str):
    """Returns the guest's conversation reference, creating one lazily for legacy accounts."""
    found = db.collection(Collection.CONVERSATIONS).where(filter=FieldFilter("uid", "==", uid)).limit(1).get()
    if found:
        return found[0].reference
    ref = db.collection(Collection.CONVERSATIONS).document()
    ref.set(conversation_fields(uid))
    return ref


def append_message(
    db,
    conversation_ref,
    *,
    uid: str,
    role: MessageRole | str,
    content: str,
    doc_id: str | None = None,
    create_only: bool = False,
    extra_message_fields: dict | None = None,
    extra_conversation_fields: dict | None = None,
) -> str:
    """Atomically writes a message document and updates its parent conversation metadata."""
    messages = db.collection(Collection.MESSAGES)
    message_ref = messages.document(doc_id) if doc_id else messages.document()
    expire_at = chat_expire_at()
    payload = {
        "conversationId": conversation_ref.id,
        "uid": uid,
        "role": str(role),
        "content": content,
        **(extra_message_fields or {}),
        "createdAt": firestore.SERVER_TIMESTAMP,
        "expireAt": expire_at,
    }
    conversation_update = {
        "messageCount": firestore.Increment(1),
        "updatedAt": firestore.SERVER_TIMESTAMP,
        "expireAt": expire_at,
        **(extra_conversation_fields or {}),
    }

    batch = db.batch()
    if create_only:
        batch.create(message_ref, payload)
    else:
        batch.set(message_ref, payload)
    batch.update(conversation_ref, conversation_update)
    batch.commit()
    return message_ref.id


def recent_snapshots(db, conversation_id: str, limit: int = CHAT_HISTORY_LIMIT) -> list:
    """Returns the most recent message snapshots of a conversation, oldest first."""
    found = (
        db.collection(Collection.MESSAGES)
        .where(filter=FieldFilter("conversationId", "==", conversation_id))
        .order_by("createdAt", direction=firestore.Query.DESCENDING)
        .limit(limit)
        .get()
    )
    return list(reversed(found))


def fetch_recent_messages(db, conversation_id: str, limit: int = CHAT_HISTORY_LIMIT) -> list[dict]:
    """Returns the most recent messages of a conversation in chronological (oldest-first) order."""
    try:
        found = recent_snapshots(db, conversation_id, limit)
    except Exception:
        print("recent_messages: query failed, is the index built?")
        return []
    return [
        {"role": snap.get("role"), "content": snap.get("content"), "images": snap.to_dict().get("images", [])}
        for snap in found
    ]


def message_exists(db, doc_id: str) -> bool:
    """Returns True if a deterministic message document with `doc_id` already exists."""
    return bool(db.collection(Collection.MESSAGES).document(doc_id).get().exists)


def update_payment_message_status(db, booking_id: str, status: str) -> None:
    """Marks every payment-link message tied to `booking_id` as `paid` or `closed`."""
    try:
        snaps = db.collection(Collection.MESSAGES).where(filter=FieldFilter("paymentBookingId", "==", booking_id)).stream()
        for snap in snaps:
            snap.reference.update({"payment.status": str(status)})
    except Exception:
        print(f"could not mark the payment messages of booking {booking_id} as {status}")


def update_review_message_submitted(db, booking_id: str, *, stars: int, review_text: str) -> None:
    """Marks every check-out review invite message tied to `booking_id` as submitted with its rating and text."""
    try:
        snaps = db.collection(Collection.MESSAGES).where(filter=FieldFilter("reviewBookingId", "==", booking_id)).stream()
        for snap in snaps:
            snap.reference.update(
                {
                    "review.status": "submitted",
                    "review.stars": stars,
                    "review.reviewText": review_text,
                }
            )
    except Exception:
        print(f"could not mark the review messages of booking {booking_id} as submitted")
