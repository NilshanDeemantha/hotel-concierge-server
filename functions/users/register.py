"""POST /register endpoint for creating a guest account."""

from firebase_functions import https_fn

from core.config import POST_ONLY_CORS
from core.http import client_ip, run_post_endpoint
from users import service, validation
from users.constants import MAX_BODY_BYTES


@https_fn.on_request(cors=POST_ONLY_CORS)
def register(req: https_fn.Request) -> https_fn.Response:
    """Creates an account, its profile, and its conversation. Body: {name, phone?, email, password}."""

    def handle() -> tuple[dict, int]:
        details = validation.validate_signup(req.get_json(silent=True))
        service.check_rate_limit(client_ip(req.headers.get("X-Forwarded-For")))
        service.create_account(details)
        return {"status": "created"}, 201

    return run_post_endpoint(req, max_body_bytes=MAX_BODY_BYTES, label="register", handler=handle)
