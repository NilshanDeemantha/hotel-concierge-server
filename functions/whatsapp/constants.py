"""Limits, Graph API settings, and fixed guest texts for the WhatsApp channel."""

import os

from core.config import SITE_URL

# Local testing can point this at a fake Graph API; production always uses Meta's.
GRAPH_URL = os.environ.get("WHATSAPP_GRAPH_URL", "https://graph.facebook.com/v23.0")
SEND_TIMEOUT_SECONDS = 15
WEBHOOK_MAX_BODY_BYTES = 256 * 1024

# Meta limits: text body 4096 characters, interactive body 1024, button label 20.
MAX_TEXT_CHARS = 4096
MAX_BUTTON_BODY_CHARS = 1024
PAY_BUTTON = "Pay now"
INVITE_BUTTON = "Create login"
BUTTON_FALLBACK_BODY = "Tap the button below."

# How many recent messages a send pass looks at to find unsent ones.
SEND_LOOKBACK = 10

# Per-number and total inbound messages per hour (each one can cost a Gemini call).
RATE_WINDOW_SECONDS = 3600
MAX_MESSAGES_PER_NUMBER = 40
MAX_MESSAGES_TOTAL = 600

DEFAULT_GUEST_NAME = "WhatsApp guest"
NON_TEXT_CONTENT = "[{kind} message]"
TEXT_ONLY_REPLY = "Sorry, I can only read text and voice messages here. Please type or record your question."
VOICE_TOO_LONG_REPLY = "Sorry, that voice message is too long for me. Please send a shorter one or type your question."
INVITE_TEXT = (
    "To chat with us during your stay (dining, requests and anything else), create your login on our website "
    "with the button below. Use this WhatsApp number when it asks for your phone. This WhatsApp chat was for "
    "your booking only, so I won't answer here any more."
)
INVITE_AGAIN_TEXT = (
    "This WhatsApp chat was only for your booking. To chat with us about anything else, create your login on "
    "our website with the button below, using this WhatsApp number as your phone."
)
LOGIN_TEXT = f"This WhatsApp chat was only for your booking. Please log in at {SITE_URL}/login to chat with us."
