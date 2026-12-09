"""Hands an escalated conversation back to Xenia without sending a staff reply."""

from firebase_admin import firestore

from concierge.context import escalation
from core.enums import Collection
from core.errors import AdminError


def hand_back(body: dict) -> dict:
    """Clears `needsAdmin` on `conversationId` so Xenia resumes answering."""
    conversation_id = body.get("conversationId")
    if not isinstance(conversation_id, str) or not conversation_id:
        raise AdminError(400, "Invalid conversation id.")
    ref = firestore.client().collection(Collection.CONVERSATIONS).document(conversation_id)
    if not ref.get().exists:
        raise AdminError(404, "Conversation not found.")
    ref.update(escalation.HANDED_BACK)
    return {"handedBack": True}
