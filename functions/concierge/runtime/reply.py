"""Invokes Gemini with Xenia's prompt, conversation history, and modular toolsets."""

from firebase_functions.params import SecretParam
from google import genai
from google.genai import types

from bookings import validation as booking_validation
from concierge.constants import BOOKED_FALLBACK, FALLBACK, MAX_OUTPUT_TOKENS, MODEL
from concierge.prompts.builder import build_model_history, build_system_instruction, load_conversation_rows
from concierge.runtime.effects import ReplyEffects
from concierge.tools import ToolContext, make_tools
from core.enums import MessageChannel

# Stored in Secret Manager: firebase functions:secrets:set GEMINI_API_KEY
GEMINI_API_KEY = SecretParam("GEMINI_API_KEY")


def generate_reply(message: dict, message_id: str, effects: ReplyEffects) -> str:
    """Generates Xenia's reply via Gemini and populates `effects` with any tool-triggered notices."""
    client = genai.Client(api_key=GEMINI_API_KEY.value)
    whatsapp = message.get("channel") == MessageChannel.WHATSAPP
    rows = load_conversation_rows(message)
    already_sent = frozenset(url for row in rows for url in row.get("images") or [])
    ctx = ToolContext(
        uid=message["uid"],
        conversation_id=message["conversationId"],
        message_id=message_id,
        effects=effects,
        already_sent_images=already_sent,
    )

    response = client.models.generate_content(
        model=MODEL,
        contents=build_model_history(rows),
        config=types.GenerateContentConfig(
            system_instruction=build_system_instruction(message["uid"], booking_validation.today(), whatsapp=whatsapp),
            tools=make_tools(ctx, booking_only=whatsapp),
            max_output_tokens=MAX_OUTPUT_TOKENS,
        ),
    )
    return (response.text or "").strip() or FALLBACK
