"""Deterministic confirmation text and notice delivery for guest dining requests."""

from google.api_core.exceptions import AlreadyExists

from concierge.runtime import chat
from core.enums import DiningService, meal_plan_label
from utils.datetime_utils import format_hotel_clock, format_hotel_clock_and_date
from utils.formatting import format_lkr


def _format_dishes(request: dict) -> str:
    return "; ".join(
        f"{item['name']} ({format_lkr(item['priceLKR'])}"
        + (f", your request: {item['specialRequest']}" if item.get("specialRequest") else "")
        + ")"
        for item in request["items"]
    )


def _format_delivery(request: dict) -> str:
    return (
        f"will be brought to room {request['roomNumber']}"
        if request["service"] == DiningService.ROOM
        else "will be served at the restaurant"
    )


def _format_timing(request: dict) -> str:
    requested_for = request.get("requestedFor")
    prep_start_at = request.get("prepStartAt")
    prep_minutes = request.get("prepMinutes")
    if not requested_for or not prep_start_at:
        return "To change anything, just tell me here."

    serve_text = format_hotel_clock_and_date(requested_for)
    cutoff_clock = format_hotel_clock(prep_start_at)
    prep_clause = f" (preparation time: {prep_minutes} minutes)" if prep_minutes else ""
    return (
        f"Requested serving time: {serve_text}{prep_clause}. "
        f"Please let me know before {cutoff_clock} (Sri Lanka time) if you would like to change or cancel any dishes — "
        f"the restaurant will begin preparing your meal after {cutoff_clock}."
    )


def _format_package_billing(request: dict) -> str:
    if "includedInMealPlan" not in request:
        return ""
    board = meal_plan_label(request.get("mealPlan")) or "Bed & Breakfast"
    if request["includedInMealPlan"]:
        return f" Included in your {board} package (no extra charge at check-out)."
    billable = int(request.get("billableLKR") or request.get("totalLKR") or 0)
    return f" Note: This meal is outside your {board} package, so {format_lkr(billable)} will be added to your stay bill at check-out."


def request_text(request: dict) -> str:
    """Formats the exact server-written dining request confirmation message."""
    return (
        f"Your dining request {request['reference']} is received: {_format_dishes(request)}. "
        f"Total {format_lkr(request['totalLKR'])}.{_format_package_billing(request)} "
        f"It {_format_delivery(request)}. {_format_timing(request)}"
    )


def updated_text(request: dict) -> str:
    """Formats the deterministic confirmation message after a guest updates a dining request."""
    return (
        f"Your dining request {request['reference']} has been updated: {_format_dishes(request)}. "
        f"Total {format_lkr(request['totalLKR'])}.{_format_package_billing(request)} "
        f"It {_format_delivery(request)}. {_format_timing(request)}"
    )


def cancelled_text(request: dict) -> str:
    """Formats the deterministic notice after a guest cancels a dining request before preparation starts."""
    return (
        f"Your dining request {request['reference']} ({request.get('meal', 'meal')}) has been cancelled "
        "before kitchen preparation began."
    )


def send_confirmation(message: dict, message_id: str, request: dict) -> None:
    """Saves the idempotent dining request confirmation message in the guest's conversation."""
    try:
        chat.save_notice(
            message["conversationId"],
            message["uid"],
            f"{message_id}-dining-placed-{request['reference']}",
            request_text(request),
        )
    except AlreadyExists:
        pass


def send_update_confirmation(message: dict, message_id: str, request: dict) -> None:
    """Saves the idempotent dining request update confirmation in the guest's conversation."""
    try:
        chat.save_notice(
            message["conversationId"],
            message["uid"],
            f"{message_id}-dining-updated-{request['reference']}",
            updated_text(request),
        )
    except AlreadyExists:
        pass


def send_cancellation(message: dict, message_id: str, request: dict) -> None:
    """Saves the idempotent dining request cancellation notice in the guest's conversation."""
    try:
        chat.save_notice(
            message["conversationId"],
            message["uid"],
            f"{message_id}-dining-cancelled-{request['reference']}",
            cancelled_text(request),
        )
    except AlreadyExists:
        pass
