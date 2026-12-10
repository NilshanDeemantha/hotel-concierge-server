"""Sends one message through the WhatsApp Cloud API."""

import json
import urllib.error
import urllib.request

from whatsapp.config import WHATSAPP_ACCESS_TOKEN, WHATSAPP_PHONE_NUMBER_ID
from whatsapp.constants import GRAPH_URL, SEND_TIMEOUT_SECONDS


class WhatsAppError(Exception):
    """The Cloud API refused a message (for example outside the 24-hour reply window)."""


def send(to: str, payload: dict) -> str:
    """Sends `payload` (type plus its object) to the WhatsApp user `to` and returns the message id."""
    body = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, **payload}
    request = urllib.request.Request(
        f"{GRAPH_URL}/{WHATSAPP_PHONE_NUMBER_ID.value}/messages",
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {WHATSAPP_ACCESS_TOKEN.value}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=SEND_TIMEOUT_SECONDS) as response:
            return json.loads(response.read())["messages"][0]["id"]
    except urllib.error.HTTPError as err:
        detail = err.read().decode(errors="replace")[:300]
        raise WhatsAppError(f"HTTP {err.code}: {detail}") from None
