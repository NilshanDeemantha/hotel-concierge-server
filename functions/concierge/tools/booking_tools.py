"""Gemini toolset for creating bookings, resending payment links, and guest cancellations."""

from bookings import room_requests, service as booking_service, validation as booking_validation
from concierge.context import memory
from concierge.runtime import chat
from concierge.tools.guarded import ToolContext, guarded
from core.enums import BookingStatus, Collection, MealPlan, MessageRole, meal_plan_label
from core.errors import BookingError
from payments import config as pay_config, refunds
from repositories import rooms_repo


def build_booking_tools(ctx: ToolContext) -> list:
    """Builds booking, payment-link resend, and cancellation tools bound to `ctx`."""

    def create_booking(
        room: str,
        check_in: str,
        check_out: str,
        adults: int,
        children: int,
        guest_has_confirmed: bool,
        meal_plan: str = MealPlan.BB.value,
    ) -> dict:
        """Books one room for the guest. Call it as soon as the guest has said yes to the exact room, meal plan,
        dates and total price: the room may be taken by then, and this call checks that. If it says the room is taken,
        tell the guest and offer other rooms; if it says "Not yet", only send the read-back again. Never say a room
        is unavailable or a booking failed unless this call said so.

        Args:
            room: the room number from check_availability (for example "101").
            check_in: arrival date, YYYY-MM-DD.
            check_out: departure date, YYYY-MM-DD.
            adults: how many adults will stay, as the guest said. Ask if they have not said.
            children: how many children will stay, 0 if none. Ask if they have not said.
            guest_has_confirmed: true only if the guest has clearly confirmed this exact booking in the chat.
            meal_plan: board basis for the stay: "BB" (Bed & Breakfast, default), "HB" (Half Board, +1 extra meal),
                or "FB" (Full Board, +2 extra meals).
        """
        print(
            f"xenia create_booking: room={room!r} {check_in}..{check_out} "
            f"{adults!r}+{children!r} plan={meal_plan!r} confirmed={guest_has_confirmed!r}"
        )
        if guest_has_confirmed is not True:
            return {"error": "Ask the guest to confirm the room, meal plan, dates and total price first."}

        def run() -> dict:
            db = ctx.db()
            room_id = rooms_repo.resolve_active_room_id(db, room)
            last_assistant = next(
                (row["content"] for row in reversed(chat.recent_messages(ctx.conversation_id)) if row["role"] == MessageRole.ASSISTANT),
                "",
            )
            number = (db.collection(Collection.ROOMS).document(room_id).get().to_dict() or {}).get("number", "")
            if problem := booking_validation.read_back_problem(last_assistant, number, check_in, check_out, children):
                print(f"xenia tool refused: {problem}")
                return {"reserved": False, "error": problem}

            made = booking_service.book_room(
                db,
                uid=ctx.uid,
                conversation_id=ctx.conversation_id,
                message_id=ctx.message_id,
                room_id=room_id,
                check_in=check_in,
                check_out=check_out,
                adults=adults,
                children=children,
                meal_plan=meal_plan,
            )
            ctx.effects.add_unique_booking(made)
            return {
                "reserved": True,
                "reference": made["reference"],
                "room": made["roomName"] or made["roomType"],
                "mealPlan": meal_plan_label(made.get("mealPlan")) or "Bed & Breakfast",
                "totalLKR": made["totalLKR"],
                "payBy": pay_config.format_time(made["paymentDeadline"]),
                "note": (
                    "The room is reserved but NOT confirmed until the guest pays. A message with the details and a "
                    "separate message with the payment link are sent automatically."
                ),
            }

        return guarded(run)

    def send_payment_link(reference: str) -> dict:
        """Sends the guest their payment link again, for a booking that is still waiting for payment. Call it when the
        guest asks for the link again or says they lost it. The link is sent as a separate message automatically:
        never write links yourself.

        Args:
            reference: the booking reference, for example "TB-1A2B3C".
        """
        def run() -> dict:
            found = booking_service.find_guest_booking(ctx.db(), ctx.uid, reference)
            if found.get("status") != BookingStatus.PAYMENT_PENDING:
                return {"status": found.get("status"), "note": "Nothing is waiting for payment on this booking."}
            ctx.effects.add_unique_resend(found)
            return {
                "status": BookingStatus.PAYMENT_PENDING,
                "note": "The payment link is being sent as a separate message.",
            }

        return guarded(run)

    def check_cancellation(reference: str) -> dict:
        """Says what would happen if the guest cancelled this booking today: the refund in LKR and the percentage
        deducted under the refund policy. It changes nothing. Call it when the guest wants to cancel or asks what
        they would get back, then tell them the numbers and ask them to confirm before calling cancel_booking.

        Args:
            reference: the booking reference, for example "TB-1A2B3C".
        """
        return guarded(lambda: refunds.quote_for(booking_service.find_guest_booking(ctx.db(), ctx.uid, reference)))

    def cancel_booking(reference: str, guest_has_confirmed: bool) -> dict:
        """Cancels the guest's booking, releases the room and refunds what the refund policy allows. Call it only
        after check_cancellation, once the guest has clearly said yes to the refund amount. A message with the
        details is sent automatically.

        Args:
            reference: the booking reference, for example "TB-1A2B3C".
            guest_has_confirmed: true only if the guest has clearly confirmed the cancellation and the refund amount.
        """
        print(f"xenia cancel_booking: {reference!r} confirmed={guest_has_confirmed!r}")
        if guest_has_confirmed is not True:
            return {"error": "Tell the guest the refund amount and ask them to confirm the cancellation first."}

        def run() -> dict:
            db = ctx.db()
            found = booking_service.find_guest_booking(db, ctx.uid, reference)
            quote = refunds.cancel(db, found)
            ctx.effects.cancelled.append((found, quote))
            return {
                "cancelled": True,
                "refundLKR": quote["refundLKR"],
                "note": "The booking is cancelled. A message with the refund details follows automatically.",
            }

        return guarded(run)

    def update_room_request(reference: str, request: str, remove: bool = False) -> dict:
        """Saves one thing the guest wants ready in their room on their booking, such as an extra bed or a baby cot, or
        takes it off again when they no longer want it. The room is prepared from this list. Call it once per thing.
        Only for things put in or set up in the room: not for food, transport, arrival times, room changes or payments.

        Args:
            reference: the booking reference, for example "TB-1A2B3C".
            request: a few plain words in English, for example "Extra bed", "Baby cot" or "2 extra pillows". To remove one,
                the exact words saved on the booking.
            remove: true only if the guest no longer wants it.
        """
        print(f"xenia update_room_request: {reference!r} remove={remove!r}")

        def run() -> dict:
            if memory.looks_secret(request or ""):
                raise BookingError("Not saved: it looks like a password, or a card or phone number. Never save those.")
            db = ctx.db()
            found = booking_service.find_guest_booking(db, ctx.uid, reference)
            saved = found.get("roomRequests") or []
            if remove and (request or "").strip().casefold() not in [item.casefold() for item in saved]:
                raise BookingError(f"Nothing was removed. The requests saved on this booking are: {', '.join(saved) or 'none'}.")
            return {
                "roomRequests": room_requests.change(
                    db, found["bookingId"], request, not remove, refuse=lambda _status, message: BookingError(message)
                ),
                "note": (
                    "The list on the booking is updated. Tell the guest the request is noted, or taken off. Never say it is "
                    "free, already in the room or certain."
                ),
            }

        return guarded(run)

    return [create_booking, send_payment_link, check_cancellation, cancel_booking, update_room_request]
