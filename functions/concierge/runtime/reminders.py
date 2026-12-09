"""AI-generated check-in morning reminders delivered idempotently through Xenia's chat."""

import traceback
from datetime import date
from pathlib import Path

from google import genai
from google.api_core.exceptions import AlreadyExists
from google.genai import types

from bookings.messages import party_text
from concierge.constants import CHECKIN_REMINDER_MAX_OUTPUT_TOKENS, MODEL
from concierge.runtime import chat
from concierge.runtime.reply import GEMINI_API_KEY
from core.config import DEFAULT_CHECK_IN_TIME, DEFAULT_CHECK_OUT_TIME, MAX_MESSAGE_CHARS
from core.enums import meal_plan_label
from repositories import bookings_repo, messages_repo, rooms_repo
from utils.datetime_utils import format_long_date, hotel_today
from utils.formatting import pluralize

REMINDER_PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "checkin_reminder.md"
REMINDER_SYSTEM_INSTRUCTION = REMINDER_PROMPT_PATH.read_text(encoding="utf-8").strip()


def reminder_doc_id(booking_id: str) -> str:
    """Deterministic message ID so each booking gets at most one check-in day reminder."""
    return f"{booking_id}-checkin-reminder"


def _first_name(guest_name: str) -> str:
    parts = (guest_name or "").strip().split()
    return parts[0] if parts else ""


def _room_summary(booking: dict) -> str:
    room_name = (booking.get("roomName") or "").strip()
    room_type = (booking.get("roomType") or "").strip()
    room_number = (booking.get("roomNumber") or "").strip()
    label = room_name or room_type or "your room"
    extras = [part for part in (room_type if room_type and room_type != label else "", f"room {room_number}" if room_number else "") if part]
    return f"{label} ({', '.join(extras)})" if extras else label


def fallback_reminder_text(booking: dict, room: dict | None = None) -> str:
    """Deterministic warm check-in morning greeting used if Gemini is unavailable or drops key details."""
    first = _first_name(booking.get("guestName", ""))
    greeting = f"Good morning, {first}!" if first else "Good morning!"
    check_in_time = booking.get("checkInTime") or DEFAULT_CHECK_IN_TIME
    check_out_time = booking.get("checkOutTime") or DEFAULT_CHECK_OUT_TIME
    check_out = format_long_date(booking["checkOut"]) if booking.get("checkOut") else ""
    nights = booking.get("nights")
    stay_tail = ""
    if nights and check_out:
        stay_tail = f" for {nights} {pluralize(nights, 'night')} until {check_out} (check-out by {check_out_time})"

    reference = (booking.get("reference") or "").strip()
    ref_part = f" (reference {reference})" if reference else ""
    board = meal_plan_label(booking.get("mealPlan"))
    board_part = f" on {board}" if board else ""
    notice = ((room or {}).get("notice") or "").strip()
    notice_part = f" Please note: {notice}." if notice else ""

    text = (
        f"{greeting} We are looking forward to welcoming you to Thambili Bay Hotel today{ref_part}. "
        f"Your {_room_summary(booking)}{board_part} will be ready for check-in from {check_in_time}{stay_tail}.{notice_part} "
        "Feel free to message me here anytime to share your expected arrival time or let us know if you need anything before you arrive."
    )
    return text[:MAX_MESSAGE_CHARS]


def build_reminder_prompt(booking: dict, room: dict | None = None) -> str:
    """Formats authoritative booking and room facts for Gemini to craft the check-in reminder."""
    check_in = format_long_date(booking["checkIn"]) if booking.get("checkIn") else ""
    check_out = format_long_date(booking["checkOut"]) if booking.get("checkOut") else ""
    check_in_time = booking.get("checkInTime") or DEFAULT_CHECK_IN_TIME
    check_out_time = booking.get("checkOutTime") or DEFAULT_CHECK_OUT_TIME
    party = party_text(booking)
    amenities = (room or {}).get("amenities") or []
    notice = ((room or {}).get("notice") or "").strip()

    lines = [
        "Booking and room facts for today's check-in:",
        f"- Guest name: {(booking.get('guestName') or 'Guest').strip()}",
        f"- Booking reference: {booking.get('reference', '')}",
        f"- Room name: {booking.get('roomName', '') or booking.get('roomType', '')}",
        f"- Room type: {booking.get('roomType', '')}",
        f"- Room number: {booking.get('roomNumber', '')}",
        f"- Check-in: {check_in} from {check_in_time}",
        f"- Check-out: {check_out} by {check_out_time}",
        f"- Nights: {booking.get('nights', '')}",
    ]
    if party:
        lines.append(f"- Party: {party}")
    if board := meal_plan_label(booking.get("mealPlan")):
        lines.append(f"- Meal plan: {board}")
    if amenities:
        lines.append(f"- Listed room features: {', '.join(amenities)}")
    if notice:
        lines.append(f"- Special room notice: {notice}")
    return "\n".join(lines)


def _is_valid_ai_reminder(text: str, booking: dict) -> bool:
    if not text or len(text) > MAX_MESSAGE_CHARS:
        return False
    room_number = str(booking.get("roomNumber") or "").strip()
    if room_number and room_number.lower() not in text.lower():
        return False
    reference = str(booking.get("reference") or "").strip()
    if reference and reference.lower() not in text.lower():
        return False
    return True


def generate_reminder_text(booking: dict, room: dict | None = None) -> str:
    """Generates a friendly plain-text check-in reminder via Gemini, falling back deterministically on failure."""
    try:
        client = genai.Client(api_key=GEMINI_API_KEY.value)
        response = client.models.generate_content(
            model=MODEL,
            contents=build_reminder_prompt(booking, room),
            config=types.GenerateContentConfig(
                system_instruction=REMINDER_SYSTEM_INSTRUCTION,
                max_output_tokens=CHECKIN_REMINDER_MAX_OUTPUT_TOKENS,
            ),
        )
        candidate = (response.text or "").strip()
        if _is_valid_ai_reminder(candidate, booking):
            return candidate
    except Exception:
        print(f"checkin reminder AI generation failed for booking {booking.get('bookingId')}")
        traceback.print_exc()

    return fallback_reminder_text(booking, room)


def send_checkin_reminders(db, on_date: date | None = None) -> dict[str, int]:
    """Finds confirmed bookings checking in on `on_date` (hotel local time) and sends each guest a chat reminder."""
    target = on_date or hotel_today()
    bookings = bookings_repo.list_confirmed_checkins_on(db, f"{target:%Y-%m-%d}")
    counts = {"checked": len(bookings), "sent": 0, "skipped": 0, "failed": 0}

    for booking in bookings:
        booking_id = booking.get("bookingId") or ""
        conversation_id = booking.get("conversationId") or ""
        uid = booking.get("uid") or ""
        if not booking_id or not conversation_id or not uid:
            counts["skipped"] += 1
            continue

        doc_id = reminder_doc_id(booking_id)
        try:
            # Skip before calling Gemini if this booking's check-in reminder was already delivered.
            if messages_repo.message_exists(db, doc_id):
                counts["skipped"] += 1
                continue

            room = rooms_repo.get_room(db, booking.get("roomId", ""))
            text = generate_reminder_text(booking, room)
            chat.save_notice(
                conversation_id,
                uid,
                doc_id,
                text,
                db=db,
                reminderBookingId=booking_id,
                reminderType="checkin_day",
            )
            counts["sent"] += 1
        except AlreadyExists:
            counts["skipped"] += 1
        except Exception:
            counts["failed"] += 1
            print(f"send_checkin_reminders failed for booking {booking_id}")
            traceback.print_exc()

    return counts
