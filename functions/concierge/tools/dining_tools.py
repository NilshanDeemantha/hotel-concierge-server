"""Gemini toolset for à la carte menu delivery, dish listing, order validation, and dining requests."""

from bookings import messages as booking_messages
from concierge.constants import DISH_PUBLIC_FIELDS
from concierge.tools.guarded import ToolContext, guarded
from core.errors import DiningError
from dining import constants as dining_constants, service as dining_service, validation as dining_validation
from repositories import menu_repo


def build_dining_tools(ctx: ToolContext) -> list:
    """Builds menu PDF, dish listing, order check, and dining request tools bound to `ctx`."""

    def send_menu(meal: str = "") -> dict:
        """Sends the guest the à la carte menu as a PDF in the chat, with a short message that gives the preparation
        time and serving hours. Call it whenever the guest asks for the menu, the food or drink list, dishes or prices of
        food, or what they can eat. The PDF and that message are sent automatically: never write links or times yourself.

        Args:
            meal: "breakfast", "lunch" or "dinner" if the guest asked about one meal; leave empty for the whole menu.
        """
        normalized = (meal or "").strip().lower()
        if normalized not in ("", *dining_constants.MEALS):
            normalized = ""
        if not ctx.effects.menus:
            ctx.effects.menus.append(normalized)
        return {
            "sent": True,
            "note": (
                "The menu PDF is sent as a separate message with the preparation times. Say in one "
                "short sentence that you are sending it."
            ),
        }

    def list_menu_dishes(meal: str) -> dict:
        """Lists the dishes of one meal's menu with their course, price in LKR, labels and a short description. Use it
        to answer questions about dishes and prices and to find the exact dish names before checking an order.

        Args:
            meal: "breakfast", "lunch" or "dinner".
        """
        def run() -> dict:
            key = (meal or "").strip().lower()
            if key not in dining_constants.MEALS:
                raise DiningError("Please tell me which meal: breakfast, lunch or dinner.")
            rows = menu_repo.list_available_dishes_for_meal(ctx.db(), key)
            return {
                "meal": key,
                "dishes": [{field: row.get(field) for field in DISH_PUBLIC_FIELDS} for row in rows],
            }

        return guarded(run)

    def check_dining_order(meal: str, dishes: list[str], special_requests: list[str] | None = None) -> dict:
        """Checks a dining order against the menu and the guest's stay, without placing it. Call it as soon as the guest
        names dishes. The rules: one meal per order, only dishes on that meal's menu, and at most one dish per course
        (one starter, one main course, one side, one dessert, one drink). If it returns an error, tell the guest exactly
        that and help them choose again. If it is fine, say the dishes and the total and ask whether the food should be
        brought to their room or they will come to the restaurant, then ask them to confirm.

        Args:
            meal: "breakfast", "lunch" or "dinner".
            dishes: the dish names as the guest gave them. Small typos and capital letters are forgiven; the result has the real names.
            special_requests: what the guest asked for each dish, like "less sugar" or "low spicy", one entry per dish in the same
                order as dishes, with an empty text for a dish with none. Leave empty if there are none.
        """
        def run() -> dict:
            db = ctx.db()
            order = dining_validation.validate_order(db, meal, dishes, special_requests)
            stay = dining_service.active_stay(db, ctx.uid, dining_service.now())
            if not stay:
                raise DiningError(dining_constants.NO_ACTIVE_STAY_ERROR)
            party = booking_messages.party_text(stay)
            note = ""
            if (stay.get("adults") or 0) + (stay.get("children") or 0) > 1:
                note = (
                    f"The stay is for {party}, but an order is one person's meal (one dish per course). Before asking "
                    "the guest to confirm, ask once who this order is for and what the others will have; they may order "
                    "for the others too, or say they will not."
                )
            return {**order, "room": stay["roomNumber"], **({"guests": party, "note": note} if note else {})}

        return guarded(run)

    def place_dining_request(
        meal: str,
        dishes: list[str],
        service: str,
        guest_has_confirmed: bool,
        special_requests: list[str] | None = None,
    ) -> dict:
        """Places the guest's dining request for the kitchen. Call it only after check_dining_order was fine and the
        guest has clearly said yes to the exact dishes and total AND has said whether the food should be brought to
        their room or they will come to the restaurant. A message with the details is sent automatically.

        Args:
            meal: "breakfast", "lunch" or "dinner".
            dishes: the dish names as the guest gave them (the real names are matched for you).
            service: "room" to have the food brought to the guest's room, or "restaurant" to eat at the restaurant.
            special_requests: the same special requests as given to check_dining_order, one per dish in the same order.
            guest_has_confirmed: true only if the guest clearly confirmed these dishes, the total and the service.
        """
        print(f"xenia place_dining_request: {meal!r} {dishes!r} {service!r} confirmed={guest_has_confirmed!r}")
        if guest_has_confirmed is not True:
            return {"error": "Tell the guest the dishes and the total, ask room or restaurant, and ask them to confirm first."}

        def run() -> dict:
            made = dining_service.create_request(
                ctx.db(),
                uid=ctx.uid,
                conversation_id=ctx.conversation_id,
                message_id=ctx.message_id,
                meal=meal,
                dishes=dishes,
                service=service,
                special_requests=special_requests,
            )
            ctx.effects.add_unique_dining(made)
            return {
                "requested": True,
                "reference": made["reference"],
                "totalLKR": made["totalLKR"],
                "service": made["service"],
                "note": "The request is with the kitchen. A message with the details follows automatically.",
            }

        return guarded(run)

    return [send_menu, list_menu_dishes, check_dining_order, place_dining_request]
