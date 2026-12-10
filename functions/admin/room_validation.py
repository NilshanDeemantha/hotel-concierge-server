"""Validation rules for admin room creation and editing."""

from admin.constants import (
    AMENITIES,
    MAX_DISCOUNT_PERCENT,
    MAX_MAX_GUESTS,
    MAX_NAME_CHARS,
    MAX_NOTICE_CHARS,
    MAX_PHOTOS,
    MAX_PHOTO_URL_CHARS,
    MAX_PRICE_LKR,
    MIN_DISCOUNT_PERCENT,
    MIN_MAX_GUESTS,
    MIN_PHOTOS,
    ROOM_ID_RE,
    ROOM_NUMBER_RE,
    ROOM_TYPES,
)
from core.config import ROOM_PHOTO_URL_PREFIX
from core.enums import Amenity, RoomType, default_max_guests_for
from core.errors import AdminError


def calculate_discounted_price(price: int, discount_percent: int) -> int:
    """Computes the nightly price after discount, rounded half-up to the nearest whole rupee."""
    if discount_percent <= 0:
        return price
    return (price * (100 - discount_percent) + 50) // 100


def validate_room(body: dict) -> dict:
    """Validates and sanitizes an admin room save payload, raising AdminError(400) on violation."""
    room_id = body.get("id")
    if not isinstance(room_id, str) or not ROOM_ID_RE.fullmatch(room_id):
        raise AdminError(400, "Invalid room id.")

    number = body.get("number")
    room_type = body.get("type")
    active = body.get("active", True)
    name = body.get("name")
    amenities = body.get("amenities", [])
    price = body.get("price")
    discount_percent = body.get("discountPercent", 0)
    half_board_meal_price = body.get("halfBoardMealPrice", 0)
    full_board_meal_price = body.get("fullBoardMealPrice", 0)
    max_guests_raw = body.get("maxGuests")
    notice = body.get("notice", "")
    photos = body.get("photos")

    if not isinstance(number, str) or not ROOM_NUMBER_RE.fullmatch(number):
        raise AdminError(400, "Room number must be 1 to 10 letters, digits or dashes.")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= MAX_NAME_CHARS:
        raise AdminError(400, f"Room name must be 1 to {MAX_NAME_CHARS} characters.")
    if room_type not in ROOM_TYPES:
        raise AdminError(400, "Unknown room type.")
    if not isinstance(amenities, list) or len(set(amenities)) != len(amenities) or any(a not in AMENITIES for a in amenities):
        raise AdminError(400, "Unknown or repeated feature.")
    if Amenity.NON_SMOKING in amenities and Amenity.SMOKING_ALLOWED in amenities:
        raise AdminError(400, "A room cannot be both non-smoking and smoking allowed.")

    expected_prefix = f"{ROOM_PHOTO_URL_PREFIX}{room_id}%2F"
    if (
        not isinstance(photos, list)
        or not MIN_PHOTOS <= len(photos) <= MAX_PHOTOS
        or len(set(photos)) != len(photos)
        or any(not isinstance(url, str) or not url.startswith(expected_prefix) or len(url) > MAX_PHOTO_URL_CHARS for url in photos)
    ):
        raise AdminError(400, f"Add {MIN_PHOTOS} to {MAX_PHOTOS} different photos of this room.")

    if type(price) is not int or not 0 < price <= MAX_PRICE_LKR:
        raise AdminError(400, "Price must be a whole number above 0.")
    if type(discount_percent) is not int or (
        discount_percent != 0 and not MIN_DISCOUNT_PERCENT <= discount_percent <= MAX_DISCOUNT_PERCENT
    ):
        raise AdminError(400, f"Discount percentage must be a whole number between {MIN_DISCOUNT_PERCENT} and {MAX_DISCOUNT_PERCENT}.")
    if type(half_board_meal_price) is not int or not 0 <= half_board_meal_price <= MAX_PRICE_LKR:
        raise AdminError(400, "Half board meal price must be a whole number of 0 or more.")
    if type(full_board_meal_price) is not int or not 0 <= full_board_meal_price <= MAX_PRICE_LKR:
        raise AdminError(400, "Full board meal price must be a whole number of 0 or more.")
    if full_board_meal_price < half_board_meal_price:
        raise AdminError(400, "Full board meal price must be at least the half board meal price.")
    max_guests = default_max_guests_for(RoomType(room_type)) if max_guests_raw is None else max_guests_raw
    if type(max_guests) is not int or not MIN_MAX_GUESTS <= max_guests <= MAX_MAX_GUESTS:
        raise AdminError(400, f"Max guests must be a whole number between {MIN_MAX_GUESTS} and {MAX_MAX_GUESTS}.")
    if not isinstance(notice, str) or len(notice.strip()) > MAX_NOTICE_CHARS:
        raise AdminError(400, f"Special notice can be at most {MAX_NOTICE_CHARS} characters.")
    if not isinstance(active, bool):
        raise AdminError(400, "Active must be true or false.")

    discounted_price = calculate_discounted_price(price, discount_percent)
    half_board_price = discounted_price + half_board_meal_price
    full_board_price = discounted_price + full_board_meal_price

    return {
        "id": room_id,
        "number": number,
        "name": name.strip(),
        "type": room_type,
        "amenities": amenities,
        "price": price,
        "discountPercent": discount_percent,
        "discountedPrice": discounted_price,
        "halfBoardMealPrice": half_board_meal_price,
        "fullBoardMealPrice": full_board_meal_price,
        "halfBoardPrice": half_board_price,
        "fullBoardPrice": full_board_price,
        "maxGuests": max_guests,
        "notice": notice.strip(),
        "photos": photos,
        "active": active,
    }
