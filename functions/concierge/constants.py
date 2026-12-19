"""Constants, model settings, limits, regexes, and enum-derived tuples for the concierge domain."""

import re

from core.config import MEMORY_RETENTION
from core.enums import BookingStatus, HotelTopic, PromptSection

# Gemini model configuration and fallback responses.
MODEL = "gemini-3.1-flash-lite"
MAX_OUTPUT_TOKENS = 400
CHECKIN_REMINDER_MAX_OUTPUT_TOKENS = 260
FALLBACK = "Sorry, I couldn't answer just now. Please try again in a moment."
BOOKED_FALLBACK = "Your room is reserved. The details and the payment link follow."
TOOL_FAILURE_MESSAGE = "Something went wrong on our side. Please try again in a moment."

# Voice notes: the same model transcribes the audio, then Xenia answers the transcript like typed text.
VOICE_PLACEHOLDER = "[voice message]"
TRANSCRIPT_MAX_OUTPUT_TOKENS = 1024
TRANSCRIBE_PROMPT = (
    "Transcribe this voice message word for word, in the language it is spoken. Write only the spoken words: "
    "no labels, notes, translation or answer. If there is no clear speech, write nothing."
)
VOICE_NOT_UNDERSTOOD = "Sorry, I couldn't make out that voice message. Please try again or type your message."

# Scheduled check-in day reminder (07:00 every morning in Sri Lanka hotel time).
CHECKIN_REMINDER_SCHEDULE = "0 7 * * *"
CHECKIN_REMINDER_TIMEZONE = "Asia/Colombo"

# Scheduled auto-archive of conversations 2 days after check-out (18:00 every day in Sri Lanka hotel time).
ARCHIVE_CONVERSATIONS_SCHEDULE = "0 18 * * *"
ARCHIVE_CONVERSATIONS_TIMEZONE = "Asia/Colombo"
ARCHIVE_AFTER_CHECKOUT_DAYS = 2

# Request limits and human-like Cloud Tasks dispatch delay window (seconds).
# 1000 UTF-8 characters can occupy up to 4 bytes each, plus JSON envelope overhead.
SEND_MESSAGE_MAX_BODY_BYTES = 4400
MIN_DELAY_SECONDS = 90
MAX_DELAY_SECONDS = 150

# Escalation settings and hand-back / unarchive reset fields.
MAX_REASON_CHARS = 200
DEFAULT_ESCALATION_REASON = "Xenia could not answer"
HANDED_BACK = {"needsAdmin": False, "escalationReason": None, "escalatedAt": None}
UNARCHIVED = {"archived": False, "archivedAt": None, "archivedReason": None}

# Guest memory retention, caps, and privacy/authority filters.
MAX_NOTES = 10
MAX_NOTE_CHARS = 120
KEEP = MEMORY_RETENTION
SECRET_RE = re.compile(r"password|passcode|\bpin\b|cvv|cvc|card number|passport", re.I)
# Bookings, payments, and discounts belong to authoritative collections, never free-text notes.
NOT_A_NOTE_RE = re.compile(
    r"\b(book(ed|ing|ings)?|reserv\w*|paid|pay(ment)?|refund\w*|discount\w*|price\w*|free of charge|complimentary|upgrade\w*|room \d+)\b",
    re.I,
)

# Enum-derived arrays and tool response projections.
HOTEL_TOPICS = HotelTopic.values()
PROMPT_SECTIONS = (PromptSection.PERSONA, PromptSection.BOOKING, PromptSection.DINING, PromptSection.GUARDRAILS)
# WhatsApp only books rooms: no dining, plus its own rules last so they win.
WHATSAPP_PROMPT_SECTIONS = (PromptSection.PERSONA, PromptSection.BOOKING, PromptSection.GUARDRAILS, PromptSection.WHATSAPP)
LIVE_BOOKING_STATUSES = (BookingStatus.CHECKED_IN, BookingStatus.CONFIRMED, BookingStatus.PAYMENT_PENDING)
DISH_PUBLIC_FIELDS = ("name", "course", "priceLKR", "prepMinutes", "labels", "description")
