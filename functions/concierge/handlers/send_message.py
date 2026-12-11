"""POST /send_message endpoint: authenticates the guest, saves their message, and queues Xenia."""

from firebase_functions import https_fn

from concierge.constants import SEND_MESSAGE_MAX_BODY_BYTES as MAX_BODY_BYTES, VOICE_PLACEHOLDER
from concierge.handlers.answer_message import enqueue_answer
from concierge.runtime import chat, voice
from core.config import POST_ONLY_CORS
from core.errors import ChatError
from core.http import run_post_endpoint, verify_bearer_claims


@https_fn.on_request(cors=POST_ONLY_CORS)
def send_message(req: https_fn.Request) -> https_fn.Response:
    """Saves the signed-in guest's message (`text`, or `voiceUrl` of their uploaded voice note) and enqueues Xenia."""

    def handle() -> tuple[dict, int]:
        claims = verify_bearer_claims(req, error_cls=ChatError)
        if claims.get("admin") is True or claims.get("restaurant") is True:
            raise ChatError(403, "Xenia guest chat is not available for internal staff accounts.")
        uid = claims["uid"]
        data = req.get_json(silent=True)
        if isinstance(data, dict) and "voiceUrl" in data:
            saved = chat.add_user_message(uid, VOICE_PLACEHOLDER, voice=voice.validate_upload(data, uid))
        else:
            saved = chat.add_user_message(uid, chat.validate_text(data))
        enqueue_answer(saved["messageId"])
        return saved, 201

    return run_post_endpoint(req, max_body_bytes=MAX_BODY_BYTES, label="send_message", handler=handle)
