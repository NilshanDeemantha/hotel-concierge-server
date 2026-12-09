"""Conversation escalation to staff and hand-back state transitions."""

from firebase_admin import firestore

from concierge.constants import DEFAULT_ESCALATION_REASON as DEFAULT_REASON
from concierge.constants import HANDED_BACK, MAX_REASON_CHARS
from core.enums import Collection
from utils.text_utils import collapse_whitespace


def escalate(db, conversation_id: str, reason: str) -> dict:
    """Marks a conversation as waiting for staff, preserving the first reason and timestamp."""
    ref = db.collection(Collection.CONVERSATIONS).document(conversation_id)
    snap = ref.get()
    if snap.exists and (snap.to_dict() or {}).get("needsAdmin"):
        return {"handedOver": True}

    ref.update({
        "needsAdmin": True,
        "escalationReason": collapse_whitespace(reason, MAX_REASON_CHARS) or DEFAULT_REASON,
        "escalatedAt": firestore.SERVER_TIMESTAMP,
    })
    return {"handedOver": True}


def is_waiting(db, conversation_id: str) -> bool:
    """Returns True when a conversation is awaiting human staff intervention."""
    snap = db.collection(Collection.CONVERSATIONS).document(conversation_id).get()
    return bool(snap.exists and (snap.to_dict() or {}).get("needsAdmin"))
