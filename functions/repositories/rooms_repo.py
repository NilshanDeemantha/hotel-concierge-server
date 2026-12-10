"""Firestore queries and mutations for the `rooms` collection."""

from firebase_admin import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from admin.room_validation import calculate_discounted_price
from core.config import DEFAULT_CHECK_IN_TIME, DEFAULT_CHECK_OUT_TIME, MAX_ROOMS_QUERY
from core.enums import Collection, MealPlan, RoomType, default_max_guests_for
from core.errors import BookingError


def effective_nightly_price(data: dict) -> int:
    """Returns the active Bed & Breakfast nightly LKR rate (rupee-rounded discounted price when discounted)."""
    price = data.get("price", 0)
    discount = data.get("discountPercent", 0)
    if type(price) is int and price > 0 and type(discount) is int and 0 < discount < 100:
        return calculate_discounted_price(price, discount)
    return price if type(price) is int else 0


def parse_meal_plan(value: str | None) -> MealPlan:
    """Normalizes a meal plan argument ('BB', 'HB', 'FB', or full name) into a `MealPlan` enum."""
    raw = (value or "").strip().lower()
    if raw in ("", "bb", "bed & breakfast", "bed and breakfast", "breakfast"):
        return MealPlan.BB
    if raw in ("hb", "half board", "half-board", "halfboard"):
        return MealPlan.HB
    if raw in ("fb", "full board", "full-board", "fullboard"):
        return MealPlan.FB
    raise BookingError("Meal plan must be Bed & Breakfast (BB), Half Board (HB), or Full Board (FB).")


def nightly_price_for_plan(data: dict, meal_plan: MealPlan = MealPlan.BB) -> int:
    """Returns the nightly LKR rate for the chosen meal plan (discounted BB + 0, 1, or 2 extra meals)."""
    bb_price = effective_nightly_price(data)
    if meal_plan == MealPlan.BB:
        return bb_price
    if meal_plan == MealPlan.HB:
        hb_meal = data.get("halfBoardMealPrice", 0)
        if type(hb_meal) is not int or hb_meal <= 0:
            raise BookingError("Half Board pricing is not configured for that room yet.")
        return bb_price + hb_meal
    fb_meal = data.get("fullBoardMealPrice", 0)
    if type(fb_meal) is not int or fb_meal <= 0:
        raise BookingError("Full Board pricing is not configured for that room yet.")
    return bb_price + fb_meal


def room_max_guests(data: dict) -> int:
    """Returns the maximum head count for a room, falling back to its room type default if unset."""
    stored = data.get("maxGuests")
    if type(stored) is int and stored > 0:
        return stored
    room_type = data.get("type", "")
    try:
        return default_max_guests_for(RoomType(room_type))
    except ValueError:
        return 2


def room_view(room_id: str, data: dict) -> dict:
    """Formats a raw room document into the public/tool-facing schema."""
    original_price = data.get("price", 0)
    discount = data.get("discountPercent", 0)
    nightly_price = effective_nightly_price(data)
    hb_meal = data.get("halfBoardMealPrice", 0)
    fb_meal = data.get("fullBoardMealPrice", 0)
    view = {
        "roomId": room_id,
        "number": data.get("number", ""),
        "name": data.get("name", ""),
        "type": data.get("type", ""),
        "maxGuests": room_max_guests(data),
        "pricePerNightLKR": nightly_price,
        "features": data.get("amenities", []),
        "checkInTime": data.get("checkIn", DEFAULT_CHECK_IN_TIME),
        "checkOutTime": data.get("checkOut", DEFAULT_CHECK_OUT_TIME),
        "notice": data.get("notice", ""),
    }
    if type(discount) is int and discount > 0 and type(original_price) is int and nightly_price < original_price:
        view["originalPricePerNightLKR"] = original_price
        view["discountPercent"] = discount
    if type(hb_meal) is int and hb_meal > 0:
        view["halfBoardMealPriceLKR"] = hb_meal
        view["halfBoardPricePerNightLKR"] = nightly_price + hb_meal
    if type(fb_meal) is int and fb_meal > 0:
        view["fullBoardMealPriceLKR"] = fb_meal
        view["fullBoardPricePerNightLKR"] = nightly_price + fb_meal
    return view


def get_room(db, room_id: str) -> dict | None:
    """Fetches a room document by ID, returning its dict or None if missing."""
    if not room_id:
        return None
    snap = db.collection(Collection.ROOMS).document(room_id).get()
    return (snap.to_dict() or {}) if snap.exists else None


def list_active_rooms(db) -> list[tuple[str, dict]]:
    """Returns active rooms sorted by room number."""
    rooms = [(snap.id, snap.to_dict() or {}) for snap in db.collection(Collection.ROOMS).limit(MAX_ROOMS_QUERY).stream()]
    return sorted((item for item in rooms if item[1].get("active")), key=lambda item: item[1].get("number", ""))


def resolve_active_room_id(db, ref: str) -> str:
    """Resolves a room reference (number, id, or exact name) to its Firestore document ID."""
    key = (ref or "").strip().lower()
    rooms = list_active_rooms(db)
    found = [room_id for room_id, data in rooms if key in (room_id.lower(), str(data.get("number", "")).lower())]
    found = found or [room_id for room_id, data in rooms if key and key == str(data.get("name", "")).lower()]
    if not found:
        raise BookingError("I could not find that room. Check the available rooms again and use the room number.")
    if len(found) > 1:
        raise BookingError("More than one room has that name. Please use the room number.")
    return found[0]


def is_room_number_taken(db, number: str, *, exclude_room_id: str) -> bool:
    """Returns True if another room document already uses `number`."""
    hits = db.collection(Collection.ROOMS).where(filter=FieldFilter("number", "==", number)).stream()
    return any(hit.id != exclude_room_id for hit in hits)


def upsert_room(db, room_id: str, fields: dict) -> dict:
    """Creates or updates a room document under `room_id` and returns its view."""
    ref = db.collection(Collection.ROOMS).document(room_id)
    payload = {**fields, "updatedAt": firestore.SERVER_TIMESTAMP}
    if ref.get().exists:
        ref.set(payload, merge=True)
    else:
        ref.set({**payload, "createdAt": firestore.SERVER_TIMESTAMP})
    return {"id": room_id, **fields}
