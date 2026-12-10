"""Loads Markdown prompt sections and assembles per-reply system instructions and Gemini history."""

from datetime import date, datetime
from pathlib import Path
from string import Template

from google.genai import types

from concierge.constants import PROMPT_SECTIONS, WHATSAPP_PROMPT_SECTIONS
from concierge.context import memory, stay
from concierge.prompts import knowledge
from concierge.runtime import chat
from core.enums import HotelTopic, MessageRole
from payments import policy
from utils.datetime_utils import format_hotel_clock, hotel_now

SECTIONS_DIR = Path(__file__).resolve().parent / "sections"


def _template_values() -> dict[str, str]:
    contact = knowledge.HOTEL[HotelTopic.CONTACT_AND_TIMES]
    getting_here = "; ".join(
        f"{place} {how.lower()}" for place, how in knowledge.HOTEL[HotelTopic.GETTING_HERE].items()
    )
    return {
        "check_in": contact["check_in"].lower(),
        "check_out": contact["check_out"].lower(),
        "reception": contact["reception"].lower(),
        "getting_here": getting_here,
        "phone": contact["phone"],
        "email": contact["email"],
        "cancellation_policy": policy.POLICY,
    }


def load_system_prompt(sections: tuple[str, ...] = PROMPT_SECTIONS) -> str:
    """Reads and renders the ordered Markdown prompt sections into Xenia's base system prompt."""
    values = _template_values()
    rendered_sections = [
        Template((SECTIONS_DIR / f"{section}.md").read_text(encoding="utf-8").strip()).substitute(values)
        for section in sections
    ]
    return "\n\n".join(rendered_sections)


SYSTEM_PROMPT = load_system_prompt()
WHATSAPP_SYSTEM_PROMPT = load_system_prompt(WHATSAPP_PROMPT_SECTIONS)


def load_conversation_rows(message: dict) -> list[dict]:
    """Loads recent conversation turns, ensuring the triggering guest message is always last."""
    rows = chat.recent_messages(message["conversationId"])
    if not rows or rows[-1]["role"] != MessageRole.USER or rows[-1]["content"] != message["content"]:
        rows.append({"role": MessageRole.USER, "content": message["content"]})
    return rows


def build_model_history(rows: list[dict]) -> list[types.Content]:
    """Converts chat rows into Gemini Content turns starting with a guest ('user') message."""
    trimmed = list(rows)
    while trimmed and trimmed[0]["role"] != MessageRole.USER:
        trimmed.pop(0)
    return [
        types.Content(
            role="user" if row["role"] == MessageRole.USER else "model",
            parts=[types.Part(text=row["content"])],
        )
        for row in trimmed
    ]


def build_system_instruction(
    uid: str,
    current_day: date,
    current_time: datetime | None = None,
    whatsapp: bool = False,
) -> str:
    """Combines the base (or WhatsApp) system prompt, current Sri Lanka date & clock time, stay context, and guest memory."""
    now_clock = format_hotel_clock(current_time or hotel_now())
    context_sections = "\n".join(filter(None, [stay.context(uid), memory.context(uid)]))
    return (
        f"{WHATSAPP_SYSTEM_PROMPT if whatsapp else SYSTEM_PROMPT}\n"
        f"Today is {current_day:%A} {current_day:%Y-%m-%d}, current time {now_clock} (Sri Lanka time).\n"
        f"{context_sections}"
    )
