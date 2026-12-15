"""Transactional booking creation and guest booking lookup."""

from datetime import date

from firebase_admin import firestore

from bookings.constants import MAX_AVAILABILITY_NOTE_CHARS, MAX_UPCOMING_PER_GUEST
from bookings.validation import parse_stay, today, validate_party
from core.config import DEFAULT_CHECK_IN_TIME, DEFAULT_CHECK_OUT_TIME
from core.enums import AvailabilityStatus, BookingStatus, Collection, MealPlan
from core.errors import BookingError
from payments import config as pay_config
from repositories import availability_repo, bookings_repo, rooms_repo, users_repo
from utils.datetime_utils import utc_now
from utils.text_utils import stable_sha1_id


def booking_id(message_id: str, room_id: str, check_in: str, check_out: str) -> str:
    """Deterministic booking ID so retrying the same message never double-books."""
    return stable_sha1_id(message_id, room_id, check_in, check_out, length=20)


def _commit_booking_tx(transaction, db, booking_ref, room_id: str, nights: list[date], base: dict) -> dict:
    """Transactional read-then-write booking creation and night reservation."""
    room_snap = db.collection(Collection.ROOMS).document(room_id).get(transaction=transaction)
    if not room_snap.exists or not (room_snap.to_dict() or {}).get("active"):
        raise BookingError("That room cannot be booked.")

    existing_booking = booking_ref.get(transaction=transaction)
    if existing_booking.exists:
        return {**existing_booking.to_dict(), "alreadyBooked": True}

    refs, existing_days = availability_repo.read_months_tx(transaction, db, room_id, nights)
    room = room_snap.to_dict()
    max_guests = rooms_repo.room_max_guests(room)
    if base["adults"] + base["children"] > max_guests:
        raise BookingError(
            f"Room {room.get('number', '')} ({room.get('type', '')}) accommodates up to {max_guests} guests. "
            "Please choose a larger suite or villa, or adjust the party size."
        )
    plan = MealPlan(base.get("mealPlan", MealPlan.BB.value))
    nightly_price = rooms_repo.nightly_price_for_plan(room, plan)
    booking = {
        **base,
        "roomNumber": room.get("number", ""),
        "roomName": room.get("name", ""),
        "roomType": room.get("type", ""),
        "pricePerNightLKR": nightly_price,
        "totalLKR": nightly_price * len(nights),
        "checkInTime": room.get("checkIn", DEFAULT_CHECK_IN_TIME),
        "checkOutTime": room.get("checkOut", DEFAULT_CHECK_OUT_TIME),
    }

    note = f"Booking {booking['reference']}, {booking['guestName']}"[:MAX_AVAILABILITY_NOTE_CHARS]
    plan = availability_repo.plan_changes(
        existing_days,
        room_id,
        nights,
        AvailabilityStatus.BOOKED,
        note,
        conflict_factory=lambda msg: BookingError(f"{msg} Please choose another room or other dates."),
    )
    for days in plan.values():
        for entry in days.values():
            if entry is not None:
                entry["bookingId"] = booking_ref.id

    availability_repo.write_plan_tx(transaction, refs, room_id, plan)
    transaction.set(booking_ref, {**booking, "createdAt": firestore.SERVER_TIMESTAMP})
    return booking


def _enforce_guest_booking_caps(db, uid: str, current_booking_id: str) -> None:
    today_iso = f"{today():%Y-%m-%d}"
    upcoming = [
        (bid, data)
        for bid, data in bookings_repo.list_guest_bookings(db, uid)
        if data.get("checkOut", "") >= today_iso
        and data.get("status") not in (BookingStatus.CANCELLED, BookingStatus.CHECKED_OUT)
    ]
    other_ids = {bid for bid, _ in upcoming} - {current_booking_id}
    if len(other_ids) >= MAX_UPCOMING_PER_GUEST:
        raise BookingError("You already have the most bookings I can make for one guest.")

    pending_count = sum(
        1 for bid, data in upcoming if bid != current_booking_id and data.get("status") == BookingStatus.PAYMENT_PENDING
    )
    if pending_count >= pay_config.MAX_PENDING_PER_GUEST:
        raise BookingError(
            "You have bookings waiting for payment. Please pay for them, or let them expire, before booking more."
        )


def book_room(
    db,
    *,
    uid: str,
    conversation_id: str,
    message_id: str,
    room_id: str,
    check_in: str,
    check_out: str,
    adults: int,
    children: int = 0,
    meal_plan: str = MealPlan.BB.value,
) -> dict:
    """Reserves a room across `check_in..check_out` inside a single Firestore transaction."""
    validate_party(adults, children)
    plan = rooms_repo.parse_meal_plan(meal_plan)
    nights = parse_stay(check_in, check_out)
    bid = booking_id(message_id, room_id, check_in, check_out)
    _enforce_guest_booking_caps(db, uid, bid)

    base = {
        "uid": uid,
        "conversationId": conversation_id,
        "roomId": room_id,
        "guestName": users_repo.get_guest_name(db, uid),
        "checkIn": check_in,
        "checkOut": check_out,
        "nights": len(nights),
        "adults": adults,
        "children": children,
        "mealPlan": plan.value,
        "status": BookingStatus.PAYMENT_PENDING.value,
        "paymentDeadline": utc_now() + pay_config.PAYMENT_WINDOW,
        "bookingId": bid,
        "reference": f"TB-{bid[:6].upper()}",
    }

    booking_ref = db.collection(Collection.BOOKINGS).document(bid)
    return firestore.transactional(_commit_booking_tx)(db.transaction(), db, booking_ref, room_id, nights, base)


def find_guest_booking(db, uid: str, reference: str) -> dict:
    """Looks up one of the guest's bookings by reference code."""
    return bookings_repo.find_guest_booking_by_reference(db, uid, reference)
