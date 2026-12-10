"""POST /send_message endpoint: authenticates the guest, saves their message, and queues Xenia."""

from firebase_functions import https_fn

from concierge.constants import SEND_MESSAGE_MAX_BODY_BYTES as MAX_BODY_BYTES
from concierge.handlers.answer_message import enqueue_answer
from concierge.runtime import chat
from core.config import POST_ONLY_CORS
from core.errors import ChatError
from core.http import run_post_endpoint, verify_bearer_claims


@https_fn.on_request(cors=POST_ONLY_CORS)
def send_message(req: https_fn.Request) -> https_fn.Response:
    """Saves the signed-in guest's message in their conversation and enqueues Xenia's reply."""

    def handle() -> tuple[dict, int]:
        claims = verify_bearer_claims(req, error_cls=ChatError)
        if claims.get("admin") is True or claims.get("restaurant") is True:
            raise ChatError(403, "Xenia guest chat is not available for internal staff accounts.")
        uid = claims["uid"]
        text = chat.validate_text(req.get_json(silent=True))
        saved = chat.add_user_message(uid, text)
        enqueue_answer(saved["messageId"])
        return saved, 201

    return run_post_endpoint(req, max_body_bytes=MAX_BODY_BYTES, label="send_message", handler=handle)
