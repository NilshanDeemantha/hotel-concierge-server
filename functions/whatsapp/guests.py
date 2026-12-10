"""WhatsApp guests: their phone account and conversation, fixed replies, and closing the chat after payment."""

import traceback

from firebase_admin import auth, firestore
from google.api_core.exceptions import AlreadyExists

from concierge.runtime import chat
from core.config import MAX_GUEST_NAME_CHARS
from core.enums import Collection, MessageChannel
from repositories import messages_repo, users_repo
from utils.text_utils import clean_single_line
from whatsapp.constants import DEFAULT_GUEST_NAME, INVITE_TEXT


def find_or_create_guest(db, wa_id: str, profile_name: str) -> dict | None:
    """Returns the guest of WhatsApp number `wa_id`, creating a password-less phone account on first contact.
    Returns None for staff accounts, which never chat as guests."""
    phone = f"+{wa_id}"
    try:
        user = auth.get_user_by_phone_number(phone)
    except auth.UserNotFoundError:
        name = clean_single_line(profile_name, MAX_GUEST_NAME_CHARS) or DEFAULT_GUEST_NAME
        user = auth.create_user(phone_number=phone, display_name=name)
        users_repo.create_user_profile_and_conversation(db, user.uid, name=name, phone=phone)

    claims = user.custom_claims or {}
    if claims.get("admin") is True or claims.get("restaurant") is True:
        return None

    conversation_ref = messages_repo.ensure_conversation_ref(db, user.uid)
    whatsapp = (conversation_ref.get().to_dict() or {}).get("whatsapp")
    if not whatsapp:
        whatsapp = {"waId": wa_id, "closedAt": None}
        conversation_ref.update({"whatsapp": whatsapp})
    return {"uid": user.uid, "conversation_ref": conversation_ref, "whatsapp": whatsapp, "registered": bool(user.email)}


def save_reply(guest: dict, message_id: str, text: str, signup_invite: bool = False) -> None:
    """Saves a fixed answer to a WhatsApp message (sent by `whatsapp_send`), under Xenia's reply id so she stays quiet."""
    extra = {"channel": MessageChannel.WHATSAPP.value, **({"signupInvite": True} if signup_invite else {})}
    try:
        chat.save_notice(guest["conversation_ref"].id, guest["uid"], chat.reply_id(message_id), text, **extra)
    except AlreadyExists:
        pass  # Meta delivered the same message twice.


def close_after_payment(booking: dict) -> None:
    """Ends a WhatsApp booking chat once its booking is paid: sends the login invite, then Xenia stops answering
    there. Does nothing for website chats. Never raises, so a payment is always confirmed."""
    try:
        db = firestore.client()
        conversation_ref = db.collection(Collection.CONVERSATIONS).document(booking["conversationId"])
        whatsapp = (conversation_ref.get().to_dict() or {}).get("whatsapp")
        if not whatsapp or whatsapp.get("closedAt"):
            return
        # Before the invite, so its link is issued to last until check-out; closedAt after, so the invite is still sent.
        conversation_ref.update({"whatsapp.inviteUntil": booking["checkOut"]})
        try:
            chat.save_notice(
                booking["conversationId"],
                booking["uid"],
                f"{booking['bookingId']}-signup-invite",
                INVITE_TEXT,
                signupInvite=True,
            )
        except AlreadyExists:
            pass
        conversation_ref.update({"whatsapp.closedAt": firestore.SERVER_TIMESTAMP})
    except Exception:
        print(f"could not close the WhatsApp chat of booking {booking.get('bookingId')}")
        traceback.print_exc()
