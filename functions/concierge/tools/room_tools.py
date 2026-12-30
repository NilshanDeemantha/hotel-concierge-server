"""Gemini toolset for room listing, room photos, and date availability search."""

from bookings import catalog
from concierge.tools.guarded import ToolContext, guarded


def build_room_tools(ctx: ToolContext) -> list:
    """Builds the room discovery and photo tools bound to `ctx`."""

    def list_rooms() -> dict:
        """Lists the rooms of the hotel that can be booked: for each room type, every room with its number, name,
        maximum guest capacity (`maxGuests`), Bed & Breakfast price per night in LKR (plus original price and
        discount % for discounted rooms, Half Board BB + 1 meal price, and Full Board BB + 2 meals price when
        configured), features and check-in and check-out times. Use it to describe rooms, capacities, discounts, meal-plan rates, and prices."""
        return guarded(lambda: catalog.list_rooms(ctx.db()))

    def show_room_photos(room: str) -> dict:
        """Sends photos of a room to the guest in the chat. Call it whenever the guest asks to see a room, its photos
        or pictures, also when they ask for more: each call sends photos they have not been sent yet. The photos are
        attached to your answer automatically: never write links.

        Args:
            room: the room number (for example "001"), or the room name.
        """
        def run() -> dict:
            seen = set(ctx.already_sent_images) | set(ctx.effects.images)
            found = catalog.room_photos(ctx.db(), room, seen)
            ctx.effects.add_images(found["urls"])
            return {
                "sent": len(found["urls"]),
                "room": found["room"],
                "number": found["number"],
                "morePhotosAvailable": found["remaining"],
            }

        return guarded(run)

    def check_availability(check_in: str, check_out: str, room_type: str = "", guests: int = 0) -> dict:
        """Finds the rooms that are free for every night of a stay, with maximum guest capacity (`maxGuests`),
        nightly rates and full stay totals in LKR for Bed & Breakfast (`totalLKR`), Half Board (`halfBoardTotalLKR`),
        and Full Board (`fullBoardTotalLKR`), plus original prices and discount percentages when discounted.

        Args:
            check_in: arrival date, YYYY-MM-DD.
            check_out: departure date, YYYY-MM-DD, after check_in. The night of the departure date is not used.
            room_type: optional room type, room name or room number such as "Standard Room", "Villa" or "001";
                leave empty for all rooms.
            guests: optional total number of guests (adults + children); when given, only rooms with enough capacity
                (`maxGuests >= guests`) are returned.
        """
        print(f"xenia check_availability: {check_in}..{check_out} type={room_type!r} guests={guests!r}")
        return guarded(lambda: catalog.find_rooms(ctx.db(), check_in, check_out, room_type, guests))

    return [list_rooms, show_room_photos, check_availability]
