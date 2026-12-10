"""Manual admin archive / unarchive handler for guest conversations."""

from firebase_admin import firestore

from concierge.constants import UNARCHIVED
from concierge.runtime.archiving import archived_fields
from core.enums import ArchiveReason, Collection
from core.errors import AdminError


def set_archived(body: dict) -> dict:
    """Marks `conversationId` archived or active (unarchived) by staff request."""
    conversation_id = body.get("conversationId")
    if not isinstance(conversation_id, str) or not conversation_id.strip() or "/" in conversation_id:
        raise AdminError(400, "Invalid conversation id.")
    conversation_id = conversation_id.strip()

    archived = body.get("archived", True)
    if not isinstance(archived, bool):
        raise AdminError(400, "archived must be true or false.")

    ref = firestore.client().collection(Collection.CONVERSATIONS).document(conversation_id)
    snap = ref.get()
    if not snap.exists:
        raise AdminError(404, "Conversation not found.")
    if archived and (snap.to_dict() or {}).get("needsAdmin"):
        raise AdminError(409, "Reply to the guest or hand the chat back to Xenia before archiving it.")

    update = archived_fields(ArchiveReason.MANUAL) if archived else UNARCHIVED
    ref.update(update)
    return {"conversationId": conversation_id, "archived": archived}
