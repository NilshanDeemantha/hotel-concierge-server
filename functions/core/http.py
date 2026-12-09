"""Shared HTTP request validation, JSON serialization, Bearer token checks, and error handling."""

import json
import traceback
from typing import Callable

from firebase_admin import auth
from firebase_admin.exceptions import FirebaseError
from firebase_functions import https_fn

from core.errors import HttpError

GENERIC_SERVER_ERROR = "Something went wrong. Please try again."


def json_response(body: dict, status: int = 200) -> https_fn.Response:
    """Serializes a dictionary as a JSON HTTP response."""
    return https_fn.Response(json.dumps(body), status=status, mimetype="application/json")


def client_ip(forwarded_for: str | None) -> str:
    """Extracts the real client IP appended last by Google's front end."""
    return forwarded_for.split(",")[-1].strip() if forwarded_for else "unknown"


def check_post_request(req: https_fn.Request, max_body_bytes: int) -> https_fn.Response | None:
    """Enforces POST method and payload size limit, returning an error response when violated."""
    if req.method != "POST":
        return json_response({"error": "Method not allowed"}, 405)
    if (req.content_length or 0) > max_body_bytes:
        return json_response({"error": "Request too large"}, 413)
    return None


def parse_json_object(req: https_fn.Request, *, allow_empty: bool = False) -> dict:
    """Parses a JSON object request body, raising HttpError(400) if malformed."""
    body = req.get_json(silent=True)
    if allow_empty and body is None and not req.get_data():
        return {}
    if not isinstance(body, dict):
        raise HttpError(400, "Body must be a JSON object.")
    return body


def verify_bearer_claims(
    req: https_fn.Request,
    *,
    check_revoked: bool = False,
    error_cls: type[HttpError] = HttpError,
) -> dict:
    """Verifies a Firebase Bearer ID token from the Authorization header and returns its claims."""
    header = req.headers.get("Authorization", "")
    try:
        if not header.startswith("Bearer "):
            raise ValueError("missing token")
        token = header[len("Bearer "):]
        return auth.verify_id_token(token, check_revoked=check_revoked) if check_revoked else auth.verify_id_token(token)
    except (ValueError, FirebaseError):
        raise error_cls(401, "Please log in again.")


def run_post_endpoint(
    req: https_fn.Request,
    *,
    max_body_bytes: int,
    label: str,
    handler: Callable[[], tuple[dict, int] | dict],
) -> https_fn.Response:
    """Standard wrapper for JSON POST endpoints: method check, body limit, HttpError and 500 handling."""
    rejected = check_post_request(req, max_body_bytes)
    if rejected is not None:
        return rejected
    try:
        result = handler()
    except HttpError as err:
        return json_response({"error": err.message}, err.status)
    except Exception:
        print(f"{label} failed unexpectedly")
        traceback.print_exc()
        return json_response({"error": GENERIC_SERVER_ERROR}, 500)
    if isinstance(result, tuple):
        payload, status = result
        return json_response(payload, status)
    return json_response(result, 200)
