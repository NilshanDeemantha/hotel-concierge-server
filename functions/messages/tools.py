"""The tools Xenia can call: hotel facts, room details, free rooms for dates, and booking.

Built per answer, because booking needs to know which guest and which message is being answered. A tool never
raises: the model gets {"error": "..."} and explains it to the guest.
"""

import traceback

from firebase_admin import firestore

from messages import booking, chat, dining, dining_request, escalation, hotel, memory, menu
from payments import config as pay, refunds


def make_tools(
    uid: str, conversation_id: str, message_id: str, booked: list[dict], images: list[str],
    already_sent: frozenset = frozenset(), resend: list[dict] | None = None, cancelled: list[tuple] | None = None,
    menus: list[str] | None = None, dining_made: list[dict] | None = None,
) -> list:
    """The tool functions for one guest message. Bookings that succeed are appended to `booked`, and photos to send
    with the answer to `images` (the model never writes image links itself). `already_sent` are the photos earlier
    messages of this conversation carried, so asking for more never repeats one. Bookings whose payment link the guest
    asked for again are appended to `resend`, bookings the guest cancelled to `cancelled` as (booking, refund quote), and a
    menu the guest asked for to `menus` as the meal they asked about ("" for all)."""
    resend = resend if resend is not None else []
    cancelled = cancelled if cancelled is not None else []
    menus = menus if menus is not None else []
    dining_made = dining_made if dining_made is not None else []

    def guarded(fn):
        try:
            return fn()
        except (booking.BookingError, dining.DiningError) as e:
            print(f"xenia tool refused: {e.message}")  # so a wrong refusal can be found in the logs
            return {"error": e.message}
        except Exception:
            print("xenia tool failed")
            traceback.print_exc()
            return {"error": "Something went wrong on our side. Please try again in a moment."}

    def list_rooms() -> dict:
        """Lists the rooms of the hotel that can be booked: for each room type, every room with its number, name,
        price per night in LKR, features and check-in and check-out times. Use it to describe rooms and prices."""
        return guarded(lambda: booking.list_rooms(firestore.client()))

    def show_room_photos(room: str) -> dict:
        """Sends photos of a room to the guest in the chat. Call it whenever the guest asks to see a room, its photos
        or pictures, also when they ask for more: each call sends photos they have not been sent yet. The photos are
        attached to your answer automatically: never write links.

        Args:
            room: the room number (for example "001"), or the room name.
        """
        def run():
            found = booking.room_photos(firestore.client(), room, set(already_sent) | set(images))
            images.extend(u for u in found["urls"] if u not in images)
            return {"sent": len(found["urls"]), "room": found["room"], "number": found["number"],
                    "morePhotosAvailable": found["remaining"]}

        return guarded(run)

    def check_availability(check_in: str, check_out: str, room_type: str = "") -> dict:
        """Finds the rooms that are free for every night of a stay, with the total price in LKR.

        Args:
            check_in: arrival date, YYYY-MM-DD.
            check_out: departure date, YYYY-MM-DD, after check_in. The night of the departure date is not used.
            room_type: optional room type name such as "Garden Room"; leave empty for all types.
        """
        return guarded(lambda: booking.find_rooms(firestore.client(), check_in, check_out, room_type))

    def create_booking(room: str, check_in: str, check_out: str, adults: int, children: int, guest_has_confirmed: bool) -> dict:
        """Books one room for the guest. Call it as soon as the guest has said yes to the exact room, dates and total
        price: the room may be taken by then, and this call checks that. If it fails, tell the guest exactly what it
        returned and offer other rooms. Never say a room is unavailable or a booking failed without calling this.

        Args:
            room: the room number from check_availability (for example "202").
            check_in: arrival date, YYYY-MM-DD.
            check_out: departure date, YYYY-MM-DD.
            adults: how many adults will stay, as the guest said. Ask if they have not said.
            children: how many children will stay, 0 if none. Ask if they have not said.
            guest_has_confirmed: true only if the guest has clearly confirmed this exact booking in the chat.
        """
        print(f"xenia create_booking: room={room!r} {check_in}..{check_out} {adults!r}+{children!r} confirmed={guest_has_confirmed!r}")
        if guest_has_confirmed is not True:
            return {"error": "Ask the guest to confirm the room, dates and total price first."}

        def run():
            db, room_id = firestore.client(), booking.resolve_room(firestore.client(), room)
            last = next((r["content"] for r in reversed(chat.recent_messages(conversation_id)) if r["role"] == "assistant"), "")
            number = (db.collection("rooms").document(room_id).get().to_dict() or {}).get("number", "")
            if problem := booking.read_back_problem(last, number, check_in, check_out):
                return {"error": problem}
            made = booking.book_room(
                firestore.client(), uid=uid, conversation_id=conversation_id, message_id=message_id,
                room_id=room_id, check_in=check_in, check_out=check_out,
                adults=adults, children=children,
            )
            if not any(b["reference"] == made["reference"] for b in booked):
                booked.append(made)
            return {"reserved": True, "reference": made["reference"], "room": made["roomName"] or made["roomType"],
                    "totalLKR": made["totalLKR"],
                    "payBy": pay.format_time(made["paymentDeadline"]),
                    "note": "The room is reserved but NOT confirmed until the guest pays. A message with the details and a "
                            "separate message with the payment link are sent automatically."}

        return guarded(run)

    def send_payment_link(reference: str) -> dict:
        """Sends the guest their payment link again, for a booking that is still waiting for payment. Call it when the
        guest asks for the link again or says they lost it. The link is sent as a separate message automatically:
        never write links yourself.

        Args:
            reference: the booking reference, for example "TB-1A2B3C".
        """
        def run():
            found = booking.find_guest_booking(firestore.client(), uid, reference)
            if found.get("status") != "payment_pending":
                return {"status": found.get("status"), "note": "Nothing is waiting for payment on this booking."}
            if not any(b["reference"] == found["reference"] for b in resend):
                resend.append(found)
            return {"status": "payment_pending", "note": "The payment link is being sent as a separate message."}

        return guarded(run)

    def check_cancellation(reference: str) -> dict:
        """Says what would happen if the guest cancelled this booking today: the refund in LKR and the percentage
        deducted under the refund policy. It changes nothing. Call it when the guest wants to cancel or asks what
        they would get back, then tell them the numbers and ask them to confirm before calling cancel_booking.

        Args:
            reference: the booking reference, for example "TB-1A2B3C".
        """
        return guarded(lambda: refunds.quote_for(booking.find_guest_booking(firestore.client(), uid, reference)))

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

        def run():
            db = firestore.client()
            found = booking.find_guest_booking(db, uid, reference)
            q = refunds.cancel(db, found)
            cancelled.append((found, q))
            return {"cancelled": True, "refundLKR": q["refundLKR"],
                    "note": "The booking is cancelled. A message with the refund details follows automatically."}

        return guarded(run)

    def list_menu_dishes(meal: str) -> dict:
        """Lists the dishes of one meal's menu with their course, price in LKR, labels and a short description. Use it
        to answer questions about dishes and prices and to find the exact dish names before checking an order.

        Args:
            meal: "breakfast", "lunch" or "dinner".
        """
        def run():
            key = (meal or "").strip().lower()
            if key not in dining.MEALS:
                raise dining.DiningError("Please tell me which meal: breakfast, lunch or dinner.")
            found = [d.to_dict() for d in firestore.client().collection("menuItems").limit(dining.MAX_MENU).stream()]
            rows = sorted((d for d in found if d.get("meal") == key and d.get("available") is True), key=lambda d: d.get("sortOrder", 0))
            return {"meal": key, "dishes": [{k: d.get(k) for k in ("name", "course", "priceLKR", "labels", "description")} for d in rows]}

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
        def run():
            db = firestore.client()
            order = dining.validate_order(db, meal, dishes, special_requests)
            stay = dining_request.active_stay(db, uid, dining_request.now())
            if not stay:
                raise dining.DiningError("Dining requests are for guests during their stay, and I could not find a confirmed "
                                         "booking on your account that covers right now.")
            party = booking.party_text(stay)
            note = ""
            if (stay.get("adults") or 0) + (stay.get("children") or 0) > 1:
                note = (f"The stay is for {party}, but an order is one person's meal (one dish per course). Before asking the guest to confirm, "
                        "ask once who this order is for and what the others will have; they may order for the others too, or say they will not.")
            return {**order, "room": stay["roomNumber"], **({"guests": party, "note": note} if note else {})}

        return guarded(run)

    def place_dining_request(meal: str, dishes: list[str], service: str, guest_has_confirmed: bool,
                             special_requests: list[str] | None = None) -> dict:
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

        def run():
            made = dining_request.create(firestore.client(), uid=uid, conversation_id=conversation_id, message_id=message_id,
                                         meal=meal, dishes=dishes, service=service, special_requests=special_requests)
            if not any(r["reference"] == made["reference"] for r in dining_made):
                dining_made.append(made)
            return {"requested": True, "reference": made["reference"], "totalLKR": made["totalLKR"], "service": made["service"],
                    "note": "The request is with the kitchen. A message with the details follows automatically."}

        return guarded(run)

    def send_menu(meal: str = "") -> dict:
        """Sends the guest the à la carte menu as a PDF in the chat, with a short message that gives the preparation
        time and serving hours. Call it whenever the guest asks for the menu, the food or drink list, dishes or prices of
        food, or what they can eat. The PDF and that message are sent automatically: never write links or times yourself.

        Args:
            meal: "breakfast", "lunch" or "dinner" if the guest asked about one meal; leave empty for the whole menu.
        """
        if meal.strip().lower() not in ("", *menu.MEALS):
            meal = ""
        if not menus:
            menus.append(meal.strip().lower())
        return {"sent": True, "note": "The menu PDF is sent as a separate message with the preparation times. Say in one "
                                      "short sentence that you are sending it."}

    def remember_guest_note(note: str) -> dict:
        """Saves one short note about the guest for later in this stay or their next stay. Call it when the guest tells you
        something that would help us look after them, such as a diet or allergy, when they arrive, who they travel with, or an
        occasion they celebrate. Write it in one short sentence from what the guest said, never from a guess. Do not save
        questions, small talk, payment details, passwords, or anything about other people. Say nothing about saving it unless asked.

        Args:
            note: One short sentence, for example "Vegetarian" or "Arrives around 11pm on 20 Dec".
        """
        def run():
            result = memory.remember(firestore.client(), uid, note)
            if not result["saved"]:  # so Xenia does not tell the guest she noted something she did not
                return {**result, "note": "Not saved. Do not say you noted or saved it. If it was a booking, payment, price or discount, say you cannot see or apply it."}
            return result

        return guarded(run)

    def escalate_to_staff(reason: str) -> dict:
        """Hands the conversation to a human when you cannot give the guest what they ask for: a question get_hotel_info and
        the other tools do not answer, a request you cannot do (or a tool refused but the guest still wants), a complaint, or
        anything you are unsure of. Never use it for something you can answer or do yourself, and never guess instead.

        Args:
            reason: One short sentence for the staff saying what the guest wants, for example "Asks if pets are allowed".
        """
        result = guarded(lambda: escalation.escalate(firestore.client(), conversation_id, reason))
        if "error" in result:
            return result
        return {**result, "note": "A person will look into it and answer in this chat. Tell the guest you will find out and come back "
                                  "to them here. Never mention staff, a team, reception, an admin or that you passed it on, and never guess the answer."}

    return [hotel.get_hotel_info, list_rooms, show_room_photos, check_availability, create_booking, send_payment_link,
            check_cancellation, cancel_booking, send_menu, list_menu_dishes, check_dining_order, place_dining_request,
            remember_guest_note, escalate_to_staff]
