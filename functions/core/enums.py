"""Centralized StrEnum definitions for Firestore collections, statuses, categories, and roles.

Every enum inherits from BaseStrEnum (Python 3.11+ StrEnum), so members behave as native strings
in JSON, Firestore, f-strings, and equality checks while providing `.values()` / `.value_list()`
for building arrays and tuples from a single source of truth.
"""

from enum import StrEnum


class BaseStrEnum(StrEnum):
    """StrEnum base offering ordered tuple/list array helpers."""

    @classmethod
    def values(cls) -> tuple[str, ...]:
        """Returns all member values in declaration order as an immutable tuple."""
        return tuple(member.value for member in cls)

    @classmethod
    def value_list(cls) -> list[str]:
        """Returns all member values in declaration order as a list."""
        return [member.value for member in cls]


class Collection(BaseStrEnum):
    """Top-level Firestore collection names."""

    USERS = "users"
    ROOMS = "rooms"
    AVAILABILITY = "availability"
    BOOKINGS = "bookings"
    PAYMENTS = "payments"
    CONVERSATIONS = "conversations"
    MESSAGES = "messages"
    MENU_ITEMS = "menuItems"
    DINING_REQUESTS = "diningRequests"
    GUEST_MEMORY = "guestMemory"
    STRIPE_EVENTS = "stripeEvents"
    REVIEWS = "reviews"
    SIGNUP_LINKS = "signupLinks"
    STAFF_INVITES = "staffInvites"
    ROOM_CLEANINGS = "roomCleanings"
    CLEANING_ASSIGNMENTS = "cleaningAssignments"


class RoomType(BaseStrEnum):
    """Room categories (must match firestore.rules and hotel-concierge-web)."""

    STANDARD_ROOM = "Standard Room"
    DELUXE_ROOM = "Deluxe Room"
    DELUXE_SUITE = "Deluxe Suite"
    PREMIUM_ROOM = "Premium Room"
    PREMIUM_SUITE = "Premium Suite"
    LUXURY_ROOM = "Luxury Room"
    LUXURY_SUITE = "Luxury Suite"
    FAMILY_SUITE = "Family Suite"
    VILLA = "Villa"


class Amenity(BaseStrEnum):
    """Allowed room facilities (must match firestore.rules and hotel-concierge-web)."""

    KING_BED = "King bed"
    QUEEN_BED = "Queen bed"
    TWO_SINGLE_BEDS = "2 single beds"
    ONE_SINGLE_BED = "1 single bed"
    AIR_CONDITIONING = "Air conditioning"
    CEILING_FAN = "Ceiling fan"
    WARDROBE = "Wardrobe"
    WIFI = "Wi-Fi"
    TV = "TV"
    HOT_WATER = "Hot water"
    MINI_FRIDGE = "Mini fridge"
    TEA_AND_COFFEE = "Tea and coffee"
    SAFE = "Safe"
    DESK = "Desk"
    BALCONY = "Balcony"
    SEA_VIEW = "Sea view"
    BATHTUB = "Bathtub"
    HAIR_DRYER = "Hair dryer"
    IRON = "Iron"
    GARDEN_VIEW = "Garden view"
    POOL_VIEW = "Pool view"
    PRIVATE_BATHROOM = "Private bathroom"
    FREE_TOILETRIES = "Free toiletries"
    TOWELS = "Towels"
    SLIPPERS = "Slippers"
    MOSQUITO_NET = "Mosquito net"
    SEATING_AREA = "Seating area"
    TELEPHONE = "Telephone"
    SATELLITE_CHANNELS = "Satellite channels"
    DAILY_HOUSEKEEPING = "Daily housekeeping"
    ROOM_SERVICE = "Room service"
    LAUNDRY_SERVICE = "Laundry service (paid)"
    FREE_PARKING = "Free parking"
    BREAKFAST_INCLUDED = "Breakfast included"
    EXTRA_BED = "Extra bed on request (paid)"
    PETS_ALLOWED = "Pets allowed"
    NON_SMOKING = "Non-smoking"
    SMOKING_ALLOWED = "Smoking allowed"
    PRIVATE_TERRACE = "Private terrace"
    PRIVATE_PLUNGE_POOL = "Private plunge pool"
    PRIVATE_GARDEN = "Private garden"
    LIVING_AREA = "Living area"
    DINING_AREA = "Dining area"
    KITCHENETTE = "Kitchenette"
    COFFEE_MACHINE = "Coffee machine"
    MINIBAR = "Minibar"
    BATHROBE = "Bathrobe"
    RAIN_SHOWER = "Rain shower"
    OUTDOOR_SHOWER = "Outdoor shower"
    CONNECTING_ROOMS = "Connecting rooms"
    SOUNDPROOFING = "Soundproofing"
    BLUETOOTH_SPEAKER = "Bluetooth speaker"
    BUTLER_SERVICE = "Butler service"
    BEACH_ACCESS = "Beach access"


CORE_ROOM_AMENITIES: tuple[Amenity, ...] = (
    Amenity.AIR_CONDITIONING,
    Amenity.WARDROBE,
    Amenity.WIFI,
    Amenity.HOT_WATER,
    Amenity.MINI_FRIDGE,
    Amenity.TEA_AND_COFFEE,
    Amenity.SAFE,
    Amenity.PRIVATE_BATHROOM,
    Amenity.FREE_TOILETRIES,
    Amenity.TOWELS,
    Amenity.DAILY_HOUSEKEEPING,
    Amenity.BREAKFAST_INCLUDED,
    Amenity.NON_SMOKING,
)


def _canonical_amenities(*extras: Amenity) -> tuple[Amenity, ...]:
    """Combines core essentials and room-specific amenities in canonical `Amenity` order."""
    selected = frozenset((*CORE_ROOM_AMENITIES, *extras))
    return tuple(amenity for amenity in Amenity if amenity in selected)


ROOM_TYPE_DEFAULT_AMENITIES: dict[RoomType, tuple[Amenity, ...]] = {
    RoomType.STANDARD_ROOM: _canonical_amenities(
        Amenity.QUEEN_BED,
        Amenity.CEILING_FAN,
        Amenity.GARDEN_VIEW,
        Amenity.PRIVATE_TERRACE,
    ),
    RoomType.DELUXE_ROOM: _canonical_amenities(
        Amenity.KING_BED,
        Amenity.TV,
        Amenity.BALCONY,
        Amenity.SEA_VIEW,
        Amenity.SEATING_AREA,
        Amenity.HAIR_DRYER,
        Amenity.RAIN_SHOWER,
        Amenity.ROOM_SERVICE,
    ),
    RoomType.DELUXE_SUITE: _canonical_amenities(
        Amenity.KING_BED,
        Amenity.TV,
        Amenity.BALCONY,
        Amenity.SEA_VIEW,
        Amenity.SEATING_AREA,
        Amenity.LIVING_AREA,
        Amenity.BATHTUB,
        Amenity.RAIN_SHOWER,
        Amenity.BATHROBE,
        Amenity.SLIPPERS,
        Amenity.HAIR_DRYER,
        Amenity.SOUNDPROOFING,
        Amenity.ROOM_SERVICE,
    ),
    RoomType.PREMIUM_ROOM: _canonical_amenities(
        Amenity.KING_BED,
        Amenity.TV,
        Amenity.DESK,
        Amenity.BALCONY,
        Amenity.SEA_VIEW,
        Amenity.BATHTUB,
        Amenity.RAIN_SHOWER,
        Amenity.BATHROBE,
        Amenity.SLIPPERS,
        Amenity.HAIR_DRYER,
        Amenity.IRON,
        Amenity.COFFEE_MACHINE,
        Amenity.MINIBAR,
        Amenity.SOUNDPROOFING,
        Amenity.ROOM_SERVICE,
    ),
    RoomType.PREMIUM_SUITE: _canonical_amenities(
        Amenity.KING_BED,
        Amenity.TV,
        Amenity.SATELLITE_CHANNELS,
        Amenity.DESK,
        Amenity.BALCONY,
        Amenity.PRIVATE_TERRACE,
        Amenity.SEA_VIEW,
        Amenity.SEATING_AREA,
        Amenity.LIVING_AREA,
        Amenity.BATHTUB,
        Amenity.RAIN_SHOWER,
        Amenity.BATHROBE,
        Amenity.SLIPPERS,
        Amenity.HAIR_DRYER,
        Amenity.IRON,
        Amenity.COFFEE_MACHINE,
        Amenity.MINIBAR,
        Amenity.BLUETOOTH_SPEAKER,
        Amenity.SOUNDPROOFING,
        Amenity.EXTRA_BED,
        Amenity.ROOM_SERVICE,
    ),
    RoomType.LUXURY_ROOM: _canonical_amenities(
        Amenity.KING_BED,
        Amenity.CEILING_FAN,
        Amenity.TV,
        Amenity.SATELLITE_CHANNELS,
        Amenity.BALCONY,
        Amenity.SEA_VIEW,
        Amenity.SEATING_AREA,
        Amenity.BATHTUB,
        Amenity.RAIN_SHOWER,
        Amenity.BATHROBE,
        Amenity.SLIPPERS,
        Amenity.HAIR_DRYER,
        Amenity.IRON,
        Amenity.COFFEE_MACHINE,
        Amenity.MINIBAR,
        Amenity.BLUETOOTH_SPEAKER,
        Amenity.SOUNDPROOFING,
        Amenity.BEACH_ACCESS,
        Amenity.ROOM_SERVICE,
    ),
    RoomType.LUXURY_SUITE: _canonical_amenities(
        Amenity.KING_BED,
        Amenity.CEILING_FAN,
        Amenity.TV,
        Amenity.SATELLITE_CHANNELS,
        Amenity.DESK,
        Amenity.BALCONY,
        Amenity.PRIVATE_TERRACE,
        Amenity.SEA_VIEW,
        Amenity.SEATING_AREA,
        Amenity.LIVING_AREA,
        Amenity.DINING_AREA,
        Amenity.BATHTUB,
        Amenity.RAIN_SHOWER,
        Amenity.OUTDOOR_SHOWER,
        Amenity.PRIVATE_PLUNGE_POOL,
        Amenity.BATHROBE,
        Amenity.SLIPPERS,
        Amenity.HAIR_DRYER,
        Amenity.IRON,
        Amenity.COFFEE_MACHINE,
        Amenity.MINIBAR,
        Amenity.BLUETOOTH_SPEAKER,
        Amenity.SOUNDPROOFING,
        Amenity.BEACH_ACCESS,
        Amenity.BUTLER_SERVICE,
        Amenity.EXTRA_BED,
        Amenity.ROOM_SERVICE,
    ),
    RoomType.FAMILY_SUITE: _canonical_amenities(
        Amenity.KING_BED,
        Amenity.TWO_SINGLE_BEDS,
        Amenity.CONNECTING_ROOMS,
        Amenity.TV,
        Amenity.SATELLITE_CHANNELS,
        Amenity.BALCONY,
        Amenity.SEA_VIEW,
        Amenity.SEATING_AREA,
        Amenity.LIVING_AREA,
        Amenity.DINING_AREA,
        Amenity.BATHTUB,
        Amenity.HAIR_DRYER,
        Amenity.IRON,
        Amenity.EXTRA_BED,
        Amenity.ROOM_SERVICE,
    ),
    RoomType.VILLA: _canonical_amenities(
        Amenity.KING_BED,
        Amenity.TWO_SINGLE_BEDS,
        Amenity.CEILING_FAN,
        Amenity.TV,
        Amenity.SATELLITE_CHANNELS,
        Amenity.PRIVATE_TERRACE,
        Amenity.PRIVATE_GARDEN,
        Amenity.PRIVATE_PLUNGE_POOL,
        Amenity.GARDEN_VIEW,
        Amenity.POOL_VIEW,
        Amenity.SEATING_AREA,
        Amenity.LIVING_AREA,
        Amenity.DINING_AREA,
        Amenity.KITCHENETTE,
        Amenity.BATHTUB,
        Amenity.RAIN_SHOWER,
        Amenity.OUTDOOR_SHOWER,
        Amenity.BATHROBE,
        Amenity.SLIPPERS,
        Amenity.HAIR_DRYER,
        Amenity.IRON,
        Amenity.COFFEE_MACHINE,
        Amenity.MINIBAR,
        Amenity.BLUETOOTH_SPEAKER,
        Amenity.SOUNDPROOFING,
        Amenity.BEACH_ACCESS,
        Amenity.BUTLER_SERVICE,
        Amenity.FREE_PARKING,
        Amenity.ROOM_SERVICE,
    ),
}


def default_amenities_for(room_type: RoomType) -> list[str]:
    """Returns the default checked amenities list for a given room type."""
    return [amenity.value for amenity in ROOM_TYPE_DEFAULT_AMENITIES[room_type]]


ROOM_TYPE_DEFAULT_DISCOUNT: dict[RoomType, int] = {
    RoomType.STANDARD_ROOM: 10,
    RoomType.DELUXE_ROOM: 15,
    RoomType.DELUXE_SUITE: 20,
    RoomType.PREMIUM_ROOM: 20,
    RoomType.PREMIUM_SUITE: 25,
    RoomType.LUXURY_ROOM: 25,
    RoomType.LUXURY_SUITE: 30,
    RoomType.FAMILY_SUITE: 35,
    RoomType.VILLA: 40,
}


def default_discount_for(room_type: RoomType) -> int:
    """Returns the default discount percentage (10–50%) for a given room type."""
    return ROOM_TYPE_DEFAULT_DISCOUNT[room_type]


# Default per-night meal-plan supplements in LKR: (half_board_1_meal, full_board_2_meals).
ROOM_TYPE_DEFAULT_BOARD_SUPPLEMENTS: dict[RoomType, tuple[int, int]] = {
    RoomType.STANDARD_ROOM: (4500, 8500),
    RoomType.DELUXE_ROOM: (5500, 10000),
    RoomType.DELUXE_SUITE: (6000, 11000),
    RoomType.PREMIUM_ROOM: (6000, 11000),
    RoomType.PREMIUM_SUITE: (6500, 12000),
    RoomType.LUXURY_ROOM: (7000, 13000),
    RoomType.LUXURY_SUITE: (8000, 15000),
    RoomType.FAMILY_SUITE: (9500, 17500),
    RoomType.VILLA: (11000, 20000),
}


def default_board_supplements_for(room_type: RoomType) -> tuple[int, int]:
    """Returns default (halfBoardMealPrice, fullBoardMealPrice) supplements in LKR for a room type."""
    return ROOM_TYPE_DEFAULT_BOARD_SUPPLEMENTS[room_type]


# Default maximum guest capacity (head count) per room type.
ROOM_TYPE_DEFAULT_MAX_GUESTS: dict[RoomType, int] = {
    RoomType.STANDARD_ROOM: 2,
    RoomType.DELUXE_ROOM: 2,
    RoomType.DELUXE_SUITE: 3,
    RoomType.PREMIUM_ROOM: 2,
    RoomType.PREMIUM_SUITE: 3,
    RoomType.LUXURY_ROOM: 2,
    RoomType.LUXURY_SUITE: 4,
    RoomType.FAMILY_SUITE: 4,
    RoomType.VILLA: 6,
}


def default_max_guests_for(room_type: RoomType) -> int:
    """Returns the default maximum head count for a given room type."""
    return ROOM_TYPE_DEFAULT_MAX_GUESTS[room_type]


class AvailabilityStatus(BaseStrEnum):
    """Night-level room availability actions and states."""

    BOOKED = "booked"
    BLOCKED = "blocked"
    FREE = "free"


class MealPlan(BaseStrEnum):
    """Stay board basis: BB (breakfast included), HB (BB + 1 extra meal), FB (BB + 2 extra meals)."""

    BB = "BB"
    HB = "HB"
    FB = "FB"


MEAL_PLAN_LABELS: dict[MealPlan, str] = {
    MealPlan.BB: "Bed & Breakfast",
    MealPlan.HB: "Half Board",
    MealPlan.FB: "Full Board",
}


def meal_plan_label(code: str | None) -> str:
    """Returns the human-readable board name for a stored meal plan code, or '' if unset."""
    if not code:
        return ""
    try:
        return MEAL_PLAN_LABELS[MealPlan(code)]
    except ValueError:
        return ""


class BookingStatus(BaseStrEnum):
    """Lifecycle states of a booking document."""

    PAYMENT_PENDING = "payment_pending"
    CONFIRMED = "confirmed"
    CHECKED_IN = "checked_in"
    CHECKED_OUT = "checked_out"
    CANCELLED = "cancelled"


class GuestIdType(BaseStrEnum):
    """Accepted government photo ID document types at front-desk check-in."""

    NIC = "nic"
    PASSPORT = "passport"
    DRIVING_LICENSE = "driving_license"


class FolioCategory(BaseStrEnum):
    """Allowed front-desk incidental charge categories (excluding property damages)."""

    MINIBAR = "minibar"
    LAUNDRY = "laundry"
    EXTRA_SERVICE = "extra_service"


class FrontDeskPaymentMethod(BaseStrEnum):
    """Payment methods accepted at reception when collecting incidental or extra dining charges."""

    CASH = "cash"
    CARD_POS = "card_pos"


class CancelReason(BaseStrEnum):
    """Reasons recorded when a booking transitions to cancelled."""

    GUEST_REQUEST = "guest_request"
    PAYMENT_NOT_RECEIVED = "payment_not_received"
    PAYMENT_LINK_EXPIRED = "payment_link_expired"
    PAYMENT_FAILED = "payment_failed"


class PaymentRecordStatus(BaseStrEnum):
    """Status values stored in the `payments` collection."""

    PENDING = "pending"
    PAID = "paid"
    EXPIRED = "expired"
    REFUNDED = "refunded"
    PARTIALLY_REFUNDED = "partially_refunded"
    REFUND_FAILED = "refund_failed"
    MISMATCH = "mismatch"


class RefundStatus(BaseStrEnum):
    """Status values for guest-requested refund execution on a booking."""

    PENDING = "pending"
    DONE = "done"
    FAILED = "failed"


class PaymentMessageStatus(BaseStrEnum):
    """Status reflected on payment-link chat messages (`payment.status`)."""

    PAID = "paid"
    CLOSED = "closed"


class StripeEventType(BaseStrEnum):
    """Stripe webhook event types handled by the payment webhook."""

    CHECKOUT_COMPLETED = "checkout.session.completed"
    ASYNC_PAYMENT_SUCCEEDED = "checkout.session.async_payment_succeeded"
    CHECKOUT_EXPIRED = "checkout.session.expired"
    ASYNC_PAYMENT_FAILED = "checkout.session.async_payment_failed"


class Meal(BaseStrEnum):
    """À la carte meal periods."""

    BREAKFAST = "breakfast"
    LUNCH = "lunch"
    DINNER = "dinner"


class Course(BaseStrEnum):
    """Ordered meal courses (at most one dish per course per dining request)."""

    STARTER = "starter"
    MAIN = "main"
    SIDE = "side"
    DESSERT = "dessert"
    DRINK = "drink"


class DiningService(BaseStrEnum):
    """Where a guest's dining order is delivered or served."""

    ROOM = "room"
    RESTAURANT = "restaurant"


class UserRole(BaseStrEnum):
    """Staff custom-claim role names stored on Firebase Auth tokens."""

    ADMIN = "admin"
    RESTAURANT = "restaurant"
    ROOM_SERVICE = "roomService"


class Permission(BaseStrEnum):
    """Granular operational permissions assignable separately from base roles."""

    CONVERSATIONS_MANAGE = "conversations.manage"
    BOOKINGS_MANAGE = "bookings.manage"
    PAYMENTS_VIEW = "payments.view"
    DINING_MANAGE = "dining.manage"
    ROOMS_MANAGE = "rooms.manage"
    ROOM_SERVICE_CHARGES = "room_service.charges"
    ACCESS_MANAGE = "access.manage"


ROLE_DEFAULT_PERMISSIONS: dict[UserRole, tuple[Permission, ...]] = {
    UserRole.ADMIN: tuple(Permission),
    UserRole.RESTAURANT: (Permission.DINING_MANAGE,),
    UserRole.ROOM_SERVICE: (Permission.ROOM_SERVICE_CHARGES,),
}


def is_staff_claims(claims: dict | None) -> bool:
    """Returns True when `claims` carries any internal staff role or granular staff permission."""
    if not claims:
        return False
    if any(claims.get(role.value) is True for role in UserRole):
        return True
    perms = claims.get("permissions")
    return isinstance(perms, list) and len(perms) > 0


class DiningRequestStatus(BaseStrEnum):
    """Lifecycle states of a `diningRequests` document."""

    REQUESTED = "requested"
    PREPARING = "preparing"
    SERVED = "served"
    CANCELLED = "cancelled"


class CleaningTask(BaseStrEnum):
    """Room cleaning checklist; every item must be ticked (must match CLEANING_CHECKLIST in hotel-concierge-web)."""

    BED = "bed"
    BATHROOM = "bathroom"
    TOWELS = "towels"
    FLOOR = "floor"
    SURFACES = "surfaces"
    RUBBISH = "rubbish"
    MINIBAR = "minibar"
    APPLIANCES = "appliances"


class CleaningStatus(BaseStrEnum):
    """Lifecycle states of a `roomCleanings` document."""

    SUBMITTED = "submitted"
    APPROVED = "approved"
    SENT_BACK = "sent_back"


class MessageRole(BaseStrEnum):
    """Author roles on chat `messages` documents."""

    USER = "user"
    ASSISTANT = "assistant"
    STAFF = "staff"


class MessageChannel(BaseStrEnum):
    """Where a chat message came from or was delivered to, when not the website chat (`messages.channel`)."""

    WHATSAPP = "whatsapp"


class HotelTopic(BaseStrEnum):
    """Knowledge topics exposed via `get_hotel_info`."""

    ROOMS = "rooms"
    DINING_AND_ACTIVITIES = "dining_and_activities"
    CONTACT_AND_TIMES = "contact_and_times"
    GETTING_HERE = "getting_here"
    CANCELLATION_AND_REFUNDS = "cancellation_and_refunds"


class PromptSection(BaseStrEnum):
    """Ordered Markdown sections assembled into Xenia's system prompt."""

    PERSONA = "persona"
    BOOKING = "booking"
    DINING = "dining"
    GUARDRAILS = "guardrails"
    WHATSAPP = "whatsapp"


class ReviewCategory(BaseStrEnum):
    """Stay aspects guests rate in the check-out Google review modal."""

    ROOM = "room"
    FOOD = "food"
    PLACE = "place"
    VALUE = "value"
    SERVICE = "service"


class ReviewOption(BaseStrEnum):
    """Allowed per-category rating choices in the check-out review modal."""

    EXCELLENT = "excellent"
    GOOD = "good"
    NORMAL = "normal"
    BAD = "bad"


class ReviewMessageStatus(BaseStrEnum):
    """Lifecycle status reflected on check-out review chat messages (`review.status`)."""

    PENDING = "pending"
    SUBMITTED = "submitted"


class ArchiveReason(BaseStrEnum):
    """Reason recorded when a guest conversation is archived."""

    AUTO_CHECKOUT = "auto_checkout"
    MANUAL = "manual"
