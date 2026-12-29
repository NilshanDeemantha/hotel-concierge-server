"""Firebase Cloud Functions entry point.

Every function listed in `__all__` is discovered and deployed by the Firebase CLI.
Domain implementations live under `users/`, `concierge/`, `bookings/`, `dining/`, `payments/`, `admin/`, `cleaning/`, and `whatsapp/`.
"""

import firebase_admin
from firebase_functions import options

from core.config import REGION

firebase_admin.initialize_app()

# Cost guard: at most one small instance in the same region as Firestore.
options.set_global_options(
    region=REGION,
    max_instances=1,
    memory=options.MemoryOption.MB_256,
)

# Imports stay below set_global_options because Firebase decorators capture global options at definition time.
from admin.endpoints import (  # noqa: E402
    admin_archive_conversation,
    admin_assign_cleaning,
    admin_change_room_request,
    admin_hand_back,
    admin_invite_staff,
    admin_list_access,
    admin_revoke_invite,
    admin_save_room,
    admin_send_message,
    admin_set_availability,
    admin_update_user_access,
)
from cleaning.handlers import submit_cleaning  # noqa: E402
from concierge.handlers.answer_message import answer  # noqa: E402
from concierge.handlers.archive_conversations import archive_checked_out_conversations  # noqa: E402
from concierge.handlers.checkin_reminder import send_checkin_day_reminders  # noqa: E402
from concierge.handlers.send_message import send_message  # noqa: E402
from health import health  # noqa: E402
from payments.webhook import expire_unpaid_bookings, stripe_webhook  # noqa: E402
from reviews.handlers import send_checkout_day_reviews, submit_review  # noqa: E402
from users.register import register  # noqa: E402
from whatsapp.handlers import whatsapp_send, whatsapp_webhook  # noqa: E402

__all__ = [
    "health",
    "register",
    "send_message",
    "answer",
    "admin_save_room",
    "admin_set_availability",
    "admin_send_message",
    "admin_hand_back",
    "admin_archive_conversation",
    "admin_list_access",
    "admin_invite_staff",
    "admin_update_user_access",
    "admin_revoke_invite",
    "admin_change_room_request",
    "admin_assign_cleaning",
    "submit_cleaning",
    "stripe_webhook",
    "expire_unpaid_bookings",
    "send_checkin_day_reminders",
    "archive_checked_out_conversations",
    "send_checkout_day_reviews",
    "submit_review",
    "whatsapp_webhook",
    "whatsapp_send",
]
