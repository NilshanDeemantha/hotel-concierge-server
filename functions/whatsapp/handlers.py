"""WhatsApp Cloud API webhook endpoint and the Firestore trigger that sends replies to WhatsApp."""

import hmac
import json
import traceback

from firebase_admin import firestore
from firebase_functions import firestore_fn, https_fn

from core.enums import MessageRole
from core.http import check_post_request, json_response
from whatsapp import inbound, outbound
from whatsapp.config import (
    WHATSAPP_ACCESS_TOKEN,
    WHATSAPP_APP_SECRET,
    WHATSAPP_PHONE_NUMBER_ID,
    WHATSAPP_VERIFY_TOKEN,
)
from whatsapp.constants import WEBHOOK_MAX_BODY_BYTES


# The access token downloads guest voice notes from Meta.
@https_fn.on_request(secrets=[WHATSAPP_APP_SECRET, WHATSAPP_VERIFY_TOKEN, WHATSAPP_PHONE_NUMBER_ID, WHATSAPP_ACCESS_TOKEN])
def whatsapp_webhook(req: https_fn.Request) -> https_fn.Response:
    """GET: Meta's one-time webhook verification. POST: signed guest messages and delivery statuses."""
    if req.method == "GET":
        verify_token = req.args.get("hub.verify_token", "")
        if req.args.get("hub.mode") == "subscribe" and hmac.compare_digest(verify_token, WHATSAPP_VERIFY_TOKEN.value):
            return https_fn.Response(req.args.get("hub.challenge", ""), status=200, mimetype="text/plain")
        return https_fn.Response("Forbidden", status=403, mimetype="text/plain")

    rejected = check_post_request(req, WEBHOOK_MAX_BODY_BYTES)
    if rejected is not None:
        return rejected
    raw = req.get_data()
    if not inbound.valid_signature(raw, req.headers.get("X-Hub-Signature-256", ""), WHATSAPP_APP_SECRET.value):
        return json_response({"error": "Invalid signature"}, 401)

    try:
        inbound.handle_payload(firestore.client(), json.loads(raw), WHATSAPP_PHONE_NUMBER_ID.value)
    except Exception:
        print("whatsapp_webhook failed")
        traceback.print_exc()
        return json_response({"error": "Could not process the message"}, 500)  # Meta retries; saving is idempotent.
    return json_response({"received": True}, 200)


@firestore_fn.on_document_created(
    document="messages/{messageId}",
    secrets=[WHATSAPP_ACCESS_TOKEN, WHATSAPP_PHONE_NUMBER_ID],
)
def whatsapp_send(event: firestore_fn.Event[firestore_fn.DocumentSnapshot | None]) -> None:
    """Sends new Xenia and staff messages of a WhatsApp conversation to the guest's WhatsApp."""
    message = event.data.to_dict() if event.data else None
    if not message or message.get("role") == MessageRole.USER:
        return
    outbound.flush(firestore.client(), message["conversationId"])
