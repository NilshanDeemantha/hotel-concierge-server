"""Assembles all Xenia toolsets for a single guest reply."""

from concierge.tools.booking_tools import build_booking_tools
from concierge.tools.dining_tools import build_dining_tools
from concierge.tools.guarded import ToolContext
from concierge.tools.guest_tools import build_guest_tools
from concierge.tools.hotel_tools import get_hotel_info
from concierge.tools.room_tools import build_room_tools
from concierge.tools.spa_tools import build_spa_tools


# WhatsApp books rooms and shows the menu (to help pick a meal plan) and the spa menu: no dining orders, and no cancelling
# (the chat closes once a booking is paid).
WHATSAPP_BOOKING_TOOLS = ("create_booking", "send_payment_link", "update_room_request")
WHATSAPP_DINING_TOOLS = ("send_menu", "list_menu_dishes")


def make_tools(ctx: ToolContext, booking_only: bool = False) -> list:
    """Returns the tool callables available to Gemini for one reply (the booking subset on WhatsApp)."""
    if booking_only:
        return [
            get_hotel_info,
            *build_room_tools(ctx),
            *(tool for tool in build_booking_tools(ctx) if tool.__name__ in WHATSAPP_BOOKING_TOOLS),
            *(tool for tool in build_dining_tools(ctx) if tool.__name__ in WHATSAPP_DINING_TOOLS),
            *build_spa_tools(ctx),
            *build_guest_tools(ctx),
        ]
    return [
        get_hotel_info,
        *build_room_tools(ctx),
        *build_booking_tools(ctx),
        *build_dining_tools(ctx),
        *build_spa_tools(ctx),
        *build_guest_tools(ctx),
    ]
