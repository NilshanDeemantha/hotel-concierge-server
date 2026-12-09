"""Static knowledge base for Thambili Bay Hotel referenced by prompts and `get_hotel_info`."""

from typing import Literal

from core.enums import HotelTopic, RoomType
from payments import policy

# Explicit Literal kept for google-genai JSON schema introspection on `get_hotel_info`.
Topic = Literal[
    "rooms",
    "dining_and_activities",
    "contact_and_times",
    "getting_here",
    "cancellation_and_refunds",
]

HOTEL = {
    HotelTopic.ROOMS: {
        "note": (
            "Eighteen rooms, all with breakfast. Use list_rooms for the rooms, prices and features, "
            "and check_availability for free dates."
        ),
        "room_types": [
            {"name": RoomType.STANDARD_ROOM, "details": "Queen bed and a shaded garden-side terrace among the palms. Sleeps 2."},
            {"name": RoomType.DELUXE_ROOM, "details": "King bed and a breezy coastal balcony overlooking the bay. Sleeps 2."},
            {"name": RoomType.DELUXE_SUITE, "details": "King bed, separate lounge area, and a wide sea-view balcony. Sleeps 2."},
            {"name": RoomType.PREMIUM_ROOM, "details": "Spacious upper-floor king room with bathtub and panoramic bay views. Sleeps 2."},
            {"name": RoomType.PREMIUM_SUITE, "details": "Generous coastal suite with living salon, bathtub, and sunset terrace. Sleeps 3."},
            {"name": RoomType.LUXURY_ROOM, "details": "Refined oceanfront king room with bespoke timber interiors and deep veranda. Sleeps 2."},
            {"name": RoomType.LUXURY_SUITE, "details": "Expansive beachfront suite with lounge, soaking tub, and private deck. Sleeps 4."},
            {"name": RoomType.FAMILY_SUITE, "details": "Two connected rooms with a lounge for the whole family. Sleeps 4."},
            {"name": RoomType.VILLA, "details": "Private standalone tropical villa among the palms with courtyard and lounge. Sleeps 4."},
        ],
    },
    HotelTopic.DINING_AND_ACTIVITIES: {
        "dining": (
            "Dining is à la carte: guests order dishes from the menu. There is no buffet. Breakfast on the terrace "
            "comes with every room. Lunch and dinner are served by the sea. The à la carte menu is available as a "
            "PDF: use send_menu."
        ),
        "spa": "Massages and herbal treatments in a tranquil coastal spa pavilion.",
        "pool": "A pool among the palms with loungers and shade, a few steps from the sand.",
        "boat_rides": "Morning and sunset rides along the coast, leaving from the bay in front of the hotel.",
        "whale_watching": "Early trips out to sea in season, with a chance to see whales and dolphins.",
        "galle_fort_walk": "A guided walk through the old fort: ramparts, the lighthouse and narrow streets of cafes.",
        "surf_lessons": "Lessons for beginners on the gentle breaks nearby, with boards provided.",
        "cooking_class": "Learn to cook a Sri Lankan rice and curry with the kitchen team, then eat it for lunch.",
    },
    HotelTopic.CONTACT_AND_TIMES: {
        "address": "12 Beach Road, Galle 80000, Sri Lanka",
        "phone": "+94 91 000 0000",
        "email": "reception@thambilibay.example",
        "check_in": "From 2:00 pm",
        "check_out": "Until 11:00 am",
        "reception": "Open 24 hours",
        "note": "The hotel is fictional, so the phone number and email are placeholders.",
    },
    HotelTopic.CANCELLATION_AND_REFUNDS: {
        "policy": policy.POLICY,
        "how_to_cancel": (
            "The guest can ask Xenia to cancel a booking; she gives the refund amount first and asks them to confirm."
        ),
    },
    HotelTopic.GETTING_HERE: {
        "Galle Fort": "10 minutes by tuk-tuk",
        "Galle railway station": "15 minutes by car",
        "Colombo airport": "About 2 hours by the Southern Expressway",
    },
}
