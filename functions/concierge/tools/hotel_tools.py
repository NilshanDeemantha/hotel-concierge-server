"""Gemini tool exposing static Thambili Bay Hotel facts by topic."""

from concierge.prompts.knowledge import HOTEL, Topic


def get_hotel_info(topic: Topic) -> dict:
    """Looks up facts about Thambili Bay Hotel.

    Args:
        topic: rooms (room types), dining_and_activities (restaurant, spa, pool, trips and classes),
            contact_and_times (address, phone, email, check-in, check-out), getting_here (travel times) or
            cancellation_and_refunds (the cancellation and refund policy).
    """
    return HOTEL.get(topic, {"error": "Unknown topic"})
