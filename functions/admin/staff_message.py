"""Admin reply handler: saves a staff message into a guest's conversation and clears escalation."""

from firebase_admin import firestore

from concierge.constants import UNARCHIVED
from concierge.context import escalation
from concierge.runtime import chat
from core.enums import Collection, MessageRole
from core.errors import AdminError, ChatError
from repositories import messages_repo


def send_staff_message(body: dict) -> dict:
    """Persists a `staff` message into `conversationId` and hands the conversation back to Xenia."""
    conversation_id = body.get("conversationId")
    if not isinstance(conversation_id, str) or not conversation_id:
        raise AdminError(400, "Invalid conversation id.")

    try:
        text = chat.validate_text(body)
    except ChatError as err:
        raise AdminError(err.status, err.message)

    db = firestore.client()
    conversation_ref = db.collection(Collection.CONVERSATIONS).document(conversation_id)
    snap = conversation_ref.get()
    if not snap.exists:
        raise AdminError(404, "Conversation not found.")

    message_id = messages_repo.append_message(
        db,
        conversation_ref,
        uid=snap.to_dict()["uid"],
        role=MessageRole.STAFF,
        content=text,
        extra_conversation_fields={**escalation.HANDED_BACK, **UNARCHIVED},
    )
    return {"messageId": message_id}
