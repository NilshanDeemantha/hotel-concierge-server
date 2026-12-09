"""Firestore queries and provisioning helpers for the `users` collection."""

from firebase_admin import firestore

from core.config import MAX_GUEST_NAME_CHARS
from core.enums import Collection
from repositories.messages_repo import conversation_fields


def get_guest_name(db, uid: str) -> str:
    """Reads a guest's display name from `users/{uid}`, defaulting to 'Guest'."""
    profile = db.collection(Collection.USERS).document(uid).get()
    if not profile.exists:
        return "Guest"
    return ((profile.to_dict() or {}).get("name") or "Guest")[:MAX_GUEST_NAME_CHARS]


def create_user_profile_and_conversation(db, uid: str, *, name: str, phone: str) -> None:
    """Atomically creates `users/{uid}` and their initial conversation document."""
    profile: dict = {"name": name, "created_at": firestore.SERVER_TIMESTAMP}
    if phone:
        profile["phone"] = phone

    batch = db.batch()
    batch.set(db.collection(Collection.USERS).document(uid), profile)
    batch.set(db.collection(Collection.CONVERSATIONS).document(), conversation_fields(uid))
    batch.commit()
