"""Spa menu chat notice delivery."""

from google.api_core.exceptions import AlreadyExists

from concierge.runtime import chat
from spa.constants import SPA_HOURS, SPA_PDF

SPA_MENU_TEXT = (
    "Here is our spa menu as a PDF, with every treatment, how long it takes and its price in LKR. "
    f"The spa is open {SPA_HOURS}. To book a treatment, please ask at reception."
)


def send(message: dict, message_id: str) -> None:
    """Saves the idempotent spa menu PDF message into the guest's conversation."""
    try:
        chat.save_notice(message["conversationId"], message["uid"], f"{message_id}-spa-menu", SPA_MENU_TEXT, document=SPA_PDF)
    except AlreadyExists:
        pass
