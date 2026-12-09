"""Assembles all Xenia toolsets for a single guest reply."""

from concierge.tools.booking_tools import build_booking_tools
from concierge.tools.dining_tools import build_dining_tools
from concierge.tools.guarded import ToolContext
from concierge.tools.guest_tools import build_guest_tools
from concierge.tools.hotel_tools import get_hotel_info
from concierge.tools.room_tools import build_room_tools


def make_tools(ctx: ToolContext) -> list:
    """Returns the complete list of tool callables available to Gemini for one reply."""
    return [
        get_hotel_info,
        *build_room_tools(ctx),
        *build_booking_tools(ctx),
        *build_dining_tools(ctx),
        *build_guest_tools(ctx),
    ]
