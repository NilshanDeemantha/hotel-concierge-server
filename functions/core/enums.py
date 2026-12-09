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


class RoomType(BaseStrEnum):
    """Room categories (must match firestore.rules and hotel-concierge-web)."""

    GARDEN_ROOM = "Garden Room"
    SEA_VIEW_DELUXE = "Sea View Deluxe"
    FAMILY_SUITE = "Family Suite"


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


class AvailabilityStatus(BaseStrEnum):
    """Night-level room availability actions and states."""

    BOOKED = "booked"
    BLOCKED = "blocked"
    FREE = "free"


class BookingStatus(BaseStrEnum):
    """Lifecycle states of a booking document."""

    PAYMENT_PENDING = "payment_pending"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"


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


class DiningRequestStatus(BaseStrEnum):
    """Lifecycle states of a `diningRequests` document."""

    REQUESTED = "requested"
    SERVED = "served"
    CANCELLED = "cancelled"


class MessageRole(BaseStrEnum):
    """Author roles on chat `messages` documents."""

    USER = "user"
    ASSISTANT = "assistant"
    STAFF = "staff"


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
