"""Sends one message through the WhatsApp Cloud API."""

import json
import urllib.error
import urllib.request

from whatsapp.config import WHATSAPP_ACCESS_TOKEN, WHATSAPP_PHONE_NUMBER_ID
from whatsapp.constants import GRAPH_URL, SEND_TIMEOUT_SECONDS


class WhatsAppError(Exception):
    """The Cloud API refused a message (for example outside the 24-hour reply window)."""


class MediaTooLarge(Exception):
    """A guest's media file is over our size limit, so it was not downloaded."""


def _authorized(url: str) -> urllib.request.Request:
    return urllib.request.Request(url, headers={"Authorization": f"Bearer {WHATSAPP_ACCESS_TOKEN.value}"})


def download_media(media_id: str, max_bytes: int) -> tuple[bytes, str]:
    """Downloads a guest's media file (for example a voice note) and returns its bytes and MIME type."""
    with urllib.request.urlopen(_authorized(f"{GRAPH_URL}/{media_id}"), timeout=SEND_TIMEOUT_SECONDS) as response:
        info = json.loads(response.read())
    if int(info.get("file_size") or 0) > max_bytes:
        raise MediaTooLarge(media_id)
    with urllib.request.urlopen(_authorized(info["url"]), timeout=SEND_TIMEOUT_SECONDS) as response:
        data = response.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise MediaTooLarge(media_id)
    return data, info.get("mime_type") or "audio/ogg"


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
