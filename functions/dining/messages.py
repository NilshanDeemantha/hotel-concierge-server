"""Deterministic confirmation text and notice delivery for guest dining requests."""

from google.api_core.exceptions import AlreadyExists

from concierge.runtime import chat
from core.enums import DiningService
from dining.service import request_id
from utils.formatting import format_lkr


def request_text(request: dict) -> str:
    """Formats the exact server-written dining request confirmation message."""
    dishes = "; ".join(
        f"{item['name']} ({format_lkr(item['priceLKR'])}"
        + (f", your request: {item['specialRequest']}" if item.get("specialRequest") else "")
        + ")"
        for item in request["items"]
    )
    delivery = (
        f"will be brought to room {request['roomNumber']}"
        if request["service"] == DiningService.ROOM
        else "will be served at the restaurant"
    )
    return (
        f"Your dining request {request['reference']} is received: {dishes}. "
        f"Total {format_lkr(request['totalLKR'])}. It {delivery}. To change anything, just tell me here."
    )


def send_confirmation(message: dict, message_id: str, request: dict) -> None:
    """Saves the idempotent dining request confirmation message in the guest's conversation."""
    try:
        chat.save_notice(
            message["conversationId"],
            message["uid"],
            f"{request_id(message_id)}-message",
            request_text(request),
        )
    except AlreadyExists:
        pass
