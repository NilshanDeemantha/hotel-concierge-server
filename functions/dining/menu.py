"""À la carte menu PDF metadata, serving hours, and chat notice delivery."""

from google.api_core.exceptions import AlreadyExists

from concierge.runtime import chat
from dining.constants import MEAL_HOURS, MENU_PDF


def menu_text(meal: str = "") -> str:
    """Formats the serving hours and preparation times sent alongside the menu PDF."""
    key = (meal or "").strip().lower()
    shown = [key] if key in MEAL_HOURS else list(MEAL_HOURS)
    lines = "; ".join(
        f"{name} is served {MEAL_HOURS[name]['served']} and takes about {MEAL_HOURS[name]['prep']} to prepare"
        for name in shown
    )
    return (
        "Here is our à la carte menu as a PDF, with every dish, a short description and its price in LKR. "
        f"{lines[0].upper() + lines[1:]}. Ask me about any dish."
    )


def send(message: dict, message_id: str, meal: str = "") -> None:
    """Saves the idempotent menu PDF message into the guest's conversation."""
    try:
        chat.save_notice(
            message["conversationId"],
            message["uid"],
            f"{message_id}-menu",
            menu_text(meal),
            document=MENU_PDF,
        )
    except AlreadyExists:
        pass
