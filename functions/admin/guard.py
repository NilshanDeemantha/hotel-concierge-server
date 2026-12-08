"""Shared admin endpoint guard: POST-only, payload cap, revoked-checked admin Bearer token, JSON body."""

from typing import Callable

from firebase_functions import https_fn

from admin.constants import MAX_BODY_BYTES
from core.errors import AdminError
from core.http import parse_json_object, run_post_endpoint, verify_bearer_claims


def require_admin(req: https_fn.Request) -> str:
    """Verifies the Bearer ID token (with revocation check) and enforces the `admin` custom claim."""
    claims = verify_bearer_claims(req, check_revoked=True, error_cls=AdminError)
    if claims.get("admin") is not True:
        raise AdminError(403, "Admin access required.")
    return claims["uid"]


def run(req: https_fn.Request, handler: Callable[[dict], dict]) -> https_fn.Response:
    """Executes an admin POST handler behind auth, size, JSON validation, and uniform error responses."""

    def handle() -> dict:
        require_admin(req)
        body = parse_json_object(req, allow_empty=True)
        return handler(body)

    return run_post_endpoint(req, max_body_bytes=MAX_BODY_BYTES, label="admin function", handler=handle)
