"""Gemini toolset for à la carte menu delivery, dish listing, order validation, scheduling, and dining requests."""

from bookings import messages as booking_messages
from concierge.constants import DISH_PUBLIC_FIELDS
from concierge.tools.guarded import ToolContext, guarded
from core.errors import DiningError
from dining import (
    constants as dining_constants,
    meal_plan as dining_meal_plan,
    service as dining_service,
    validation as dining_validation,
)
from repositories import menu_repo
from utils.datetime_utils import format_hotel_clock, format_hotel_clock_and_date
from utils.formatting import format_lkr


def build_dining_tools(ctx: ToolContext) -> list:
    """Builds menu PDF, dish listing, order check, dining request, update, and cancellation tools bound to `ctx`."""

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
        """Lists the dishes of one meal's menu with their course, price in LKR, prepMinutes, labels and a short description.
        Use it to answer questions about dishes, preparation times and prices and to find the exact dish names before checking an order.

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
                "servingHours": dining_constants.MEAL_HOURS[key]["served"],
                "dishes": [{field: row.get(field) for field in DISH_PUBLIC_FIELDS} for row in rows],
            }

        return guarded(run)

    def check_dining_order(
        meal: str,
        dishes: list[str],
        special_requests: list[str] | None = None,
        requested_time: str = "",
    ) -> dict:
        """Checks a dining order against the menu, the guest's stay, and (when provided) the requested serving time,
        without placing it. Call it as soon as the guest names dishes. Rules: one meal per order, only dishes on that
        meal's menu, and at most one dish per course (one starter, one main course, one side, one dessert, one drink).
        If `requested_time` is provided, it calculates the exact kitchen prep start / change-cutoff time (serving time
        minus dish prep time minus 5 minutes). If `requested_time` is empty, ask the guest what time they would like
        the meal served (within serving hours) and whether it should be brought to their room or served at the
        restaurant, then call check_dining_order again with `requested_time` or confirm the cutoff time before placing.

        Args:
            meal: "breakfast", "lunch" or "dinner".
            dishes: the dish names as the guest gave them. Small typos and capital letters are forgiven; the result has the real names.
            special_requests: what the guest asked for each dish, like "less sugar" or "low spicy", one entry per dish in the same
                order as dishes, with an empty text for a dish with none. Leave empty if there are none.
            requested_time: when the guest wants the meal served, e.g. "7:30 pm", "19:30", "tomorrow 8:00 am", or "asap". Leave empty if not asked yet.
        """
        def run() -> dict:
            db = ctx.db()
            current_time = dining_service.now()
            order = dining_validation.validate_order(db, meal, dishes, special_requests)
            stay = dining_service.active_stay(db, ctx.uid, current_time)
            if not stay:
                raise DiningError(dining_constants.NO_ACTIVE_STAY_ERROR)

            party = booking_messages.party_text(stay)
            notes: list[str] = []
            if (stay.get("adults") or 0) + (stay.get("children") or 0) > 1:
                notes.append(
                    f"The stay is for {party}, but an order is one person's meal (one dish per course). Before asking "
                    "the guest to confirm, ask once who this order is for and what the others will have, unless they "
                    "already said; they may order for the others too, or say they will not. When they order for several "
                    "people, check and place one order per person; never merge several people's dishes into one order or "
                    "ask them to drop dishes."
                )

            result: dict = {
                **order,
                "room": stay["roomNumber"],
                "servingHours": dining_constants.MEAL_HOURS[order["meal"]]["served"],
            }
            if (stay.get("adults") or 0) + (stay.get("children") or 0) > 1:
                result["guests"] = party

            if (requested_time or "").strip():
                schedule = dining_validation.calculate_meal_schedule(
                    order["meal"],
                    requested_time,
                    order["prepMinutes"],
                    current_time,
                    stay,
                )
                preview_dt = schedule["requestedFor"]
                result["requestedFor"] = schedule["requestedForDisplay"]
                result["prepStartAt"] = schedule["prepStartAtDisplay"]
                result["changeCutoffTime"] = schedule["prepStartClock"]
                notes.append(
                    f"Tell the guest their order takes {schedule['prepMinutes']} minutes to prepare plus a "
                    f"{schedule['changeWindowMinutes']}-minute waiting window, so they can change or cancel dishes "
                    f"before {schedule['prepStartClock']} (Sri Lanka time); after that, the restaurant will start preparing."
                )
            else:
                preview_dt = current_time
                notes.append(
                    f"Ask what time they would like their {order['meal']} served "
                    f"(serving hours: {dining_constants.MEAL_HOURS[order['meal']]['served']}) and whether they want "
                    "room delivery or to dine at the restaurant."
                )

            coverage = dining_meal_plan.preview_order_coverage(
                db,
                stay,
                meal=order["meal"],
                requested_for=preview_dt,
                total_lkr=order["totalLKR"],
            )
            result["mealPlan"] = coverage["mealPlan"]
            result["mealPlanLabel"] = coverage["mealPlanLabel"]
            result["includedInMealPlan"] = coverage["includedInMealPlan"]
            result["billableLKR"] = coverage["billableLKR"]
            if coverage["includedInMealPlan"]:
                notes.append(
                    f"This meal is included in the guest's {coverage['mealPlanLabel']} booking package (no extra charge at check-out)."
                )
            else:
                notes.append(
                    f"IMPORTANT: Clearly inform the guest before they confirm that {coverage['billingNote'].lower()}, "
                    f"so {format_lkr(coverage['billableLKR'])} will be added to their stay bill to pay at check-out."
                )

            if notes:
                result["note"] = " ".join(notes)
            return result

        return guarded(run)

    def place_dining_request(
        meal: str,
        dishes: list[str],
        service: str,
        requested_time: str,
        guest_has_confirmed: bool,
        special_requests: list[str] | None = None,
    ) -> dict:
        """Places the guest's dining request for the kitchen. Call it only after check_dining_order was fine and the
        guest has clearly said yes to the exact dishes, the requested serving time (including the change/cancel cutoff),
        and whether the food should be brought to their room or served at the restaurant. A detailed confirmation
        message with the serving time and change/cancellation cutoff is sent automatically.

        Args:
            meal: "breakfast", "lunch" or "dinner".
            dishes: the dish names as the guest gave them (the real names are matched for you).
            service: "room" to have the food brought to the guest's room, or "restaurant" to eat at the restaurant.
            requested_time: the confirmed serving time, e.g. "7:30 pm", "19:30", "tomorrow 8:00 am", or "asap".
            special_requests: the same special requests as given to check_dining_order, one per dish in the same order.
            guest_has_confirmed: true only if the guest clearly confirmed the dishes, serving time, and service.
        """
        print(
            f"xenia place_dining_request: {meal!r} {dishes!r} {service!r} "
            f"time={requested_time!r} confirmed={guest_has_confirmed!r}"
        )
        if guest_has_confirmed is not True:
            return {
                "error": (
                    "Tell the guest the dishes, total, serving time, and change/cancellation cutoff time, "
                    "ask room or restaurant, and ask them to confirm first."
                )
            }

        def run() -> dict:
            made = dining_service.create_request(
                ctx.db(),
                uid=ctx.uid,
                conversation_id=ctx.conversation_id,
                message_id=ctx.message_id,
                meal=meal,
                dishes=dishes,
                service=service,
                requested_time=requested_time,
                special_requests=special_requests,
            )
            ctx.effects.add_unique_dining(made)
            if made.get("alreadyRequested"):
                return {
                    "alreadyRequested": True,
                    "reference": made["reference"],
                    "note": (
                        f"Nothing new was saved: this exact order (same dishes, time and service) is already placed as "
                        f"{made['reference']}, so count it once. If the guest wants the same order again for another "
                        "person, ask them to confirm that second order."
                    ),
                }
            return {
                "requested": True,
                "reference": made["reference"],
                "totalLKR": made["totalLKR"],
                "service": made["service"],
                "prepMinutes": made["prepMinutes"],
                "requestedFor": format_hotel_clock_and_date(made["requestedFor"]),
                "prepStartAt": format_hotel_clock(made["prepStartAt"]),
                "note": "The request is with the kitchen. A confirmation message with the serving time and change cutoff follows automatically.",
            }

        return guarded(run)

    def update_dining_request(
        reference: str,
        dishes: list[str],
        service: str = "",
        requested_time: str = "",
        special_requests: list[str] | None = None,
        guest_has_confirmed: bool = False,
    ) -> dict:
        """Updates an open dining request (dishes, special requests, service, or serving time) ONLY before kitchen
        preparation starts (before the order's cutoff time). If the cutoff has passed or the restaurant has started
        preparing, it returns an error explaining the order can no longer be changed.

        Args:
            reference: dining request reference such as "DR-XXXXXX".
            dishes: the complete updated list of dishes for the order.
            service: updated service ("room" or "restaurant"), or empty to keep the current one.
            requested_time: updated serving time (e.g. "8:00 pm"), or empty to keep the current time.
            special_requests: special requests aligned with `dishes`, or empty if none.
            guest_has_confirmed: true only after the guest confirmed the updated dishes and timing.
        """
        if guest_has_confirmed is not True:
            return {"error": "Read back the updated dishes and new cutoff time and ask the guest to confirm first."}

        def run() -> dict:
            updated = dining_service.update_request(
                ctx.db(),
                uid=ctx.uid,
                reference=reference,
                dishes=dishes,
                service=service,
                requested_time=requested_time,
                special_requests=special_requests,
            )
            ctx.effects.add_unique_dining_update(updated)
            return {
                "updated": True,
                "reference": updated["reference"],
                "totalLKR": updated["totalLKR"],
                "service": updated["service"],
                "prepMinutes": updated["prepMinutes"],
                "requestedFor": format_hotel_clock_and_date(updated["requestedFor"]),
                "prepStartAt": format_hotel_clock(updated["prepStartAt"]),
                "note": "The updated dining request is saved. A confirmation message follows automatically.",
            }

        return guarded(run)

    def cancel_dining_request(reference: str, guest_has_confirmed: bool = False) -> dict:
        """Cancels a guest's dining request ONLY before kitchen preparation starts (before the order's cutoff time).
        If preparation has already started or the cutoff time has passed, it refuses cleanly.

        Args:
            reference: dining request reference such as "DR-XXXXXX".
            guest_has_confirmed: true only when the guest clearly asked to cancel this dining request.
        """
        if guest_has_confirmed is not True:
            return {"error": "Ask the guest to confirm they would like to cancel this dining request first."}

        def run() -> dict:
            cancelled = dining_service.cancel_request(ctx.db(), uid=ctx.uid, reference=reference)
            ctx.effects.add_unique_dining_cancel(cancelled)
            return {
                "cancelled": True,
                "reference": cancelled["reference"],
                "note": "The dining request has been cancelled before kitchen preparation began.",
            }

        return guarded(run)

    return [
        send_menu,
        list_menu_dishes,
        check_dining_order,
        place_dining_request,
        update_dining_request,
        cancel_dining_request,
    ]
