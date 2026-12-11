"""Cloud Tasks worker that generates Xenia's reply and dispatches deterministic follow-up notices."""

import random
import traceback

from firebase_admin import firestore, functions
from firebase_functions import options, tasks_fn

from bookings import messages as booking_messages
from concierge.constants import MAX_DELAY_SECONDS, MIN_DELAY_SECONDS, VOICE_NOT_UNDERSTOOD
from concierge.context import escalation
from concierge.runtime import chat, reply, voice
from concierge.runtime.effects import ReplyEffects
from core.config import REGION
from core.enums import Collection
from dining import menu as dining_menu, messages as dining_messages
from payments import config as pay_config, notices as payment_notices
from spa import menu as spa_menu


def enqueue_answer(message_id: str) -> None:
    """Enqueues an idempotent answer task (keyed by `message_id`) with a brief human-like delay."""
    delay = random.randint(MIN_DELAY_SECONDS, MAX_DELAY_SECONDS)
    functions.task_queue(f"locations/{REGION}/functions/answer").enqueue(
        {"data": {"messageId": message_id}},
        functions.TaskOptions(schedule_delay_seconds=delay, task_id=message_id),
    )


def _dispatch_follow_up_notices(db, message: dict, message_id: str, effects: ReplyEffects) -> None:
    """Sends exact server-written follow-up messages (confirmations, payment links, menu and spa PDFs, refunds)."""
    for booking in effects.booked:
        chat.save_reply(
            message,
            message_id,
            booking_messages.confirmation_text(booking),
            doc_id=f"{message_id}-confirmation-{booking['reference']}",
        )
        payment_notices.send_payment_link(db, booking, f"{message_id}-payment-{booking['reference']}")

    for booking in effects.resend:
        payment_notices.send_payment_link(db, booking, f"{message_id}-payment-{booking['reference']}")

    for meal in effects.menus:
        dining_menu.send(message, message_id, meal)

    if effects.spa_menu:
        spa_menu.send(message, message_id)

    for request in effects.dining_made:
        dining_messages.send_confirmation(message, message_id, request)

    for request in effects.dining_updated:
        dining_messages.send_update_confirmation(message, message_id, request)

    for request in effects.dining_cancelled:
        dining_messages.send_cancellation(message, message_id, request)

    for booking, quote in effects.cancelled:
        payment_notices.guest_cancelled(booking, quote)


@tasks_fn.on_task_dispatched(
    secrets=[reply.GEMINI_API_KEY, pay_config.STRIPE_SECRET_KEY],
    # Never retry LLM invocations automatically; save a fallback apology instead.
    retry_config=options.RetryConfig(max_attempts=1),
    rate_limits=options.RateLimits(max_concurrent_dispatches=2),
)
def answer(req: tasks_fn.CallableRequest) -> None:
    """Processes one queued guest message, saves Xenia's reply, and dispatches follow-up notices."""
    message_id = req.data["messageId"]
    db = firestore.client()
    message = db.collection(Collection.MESSAGES).document(message_id).get().to_dict()
    if not message or db.collection(Collection.MESSAGES).document(chat.reply_id(message_id)).get().exists:
        return  # Message deleted or already answered.
    if message.get("voice") and "transcript" not in message["voice"]:
        try:
            message = voice.transcribe(message_id, message)  # Before the staff check, so staff can read it too.
        except Exception:
            print("answer_message: the voice transcription failed")
            traceback.print_exc()
    if escalation.is_waiting(db, message["conversationId"]):
        return  # Staff owns the conversation until they reply or hand it back.
    if message.get("voice") and not message["voice"].get("transcript"):
        chat.save_reply(message, message_id, VOICE_NOT_UNDERSTOOD)  # Silence, noise, or the transcription failed.
        return

    chat.set_typing(db.collection(Collection.CONVERSATIONS).document(message["conversationId"]), True)
    effects = ReplyEffects()
    try:
        text = reply.generate_reply(message, message_id, effects)
    except Exception:
        print("answer_message: the model call failed")
        traceback.print_exc()
        text = reply.FALLBACK

    if effects.booked and text == reply.FALLBACK:
        text = reply.BOOKED_FALLBACK  # Never apologize when a booking actually succeeded.

    chat.save_reply(message, message_id, text, images=effects.images)
    _dispatch_follow_up_notices(db, message, message_id, effects)
