"""Shared admin endpoint guard: POST-only, payload cap, revoked-checked admin Bearer token, JSON body."""

from typing import Callable

from firebase_functions import https_fn

from admin.constants import MAX_BODY_BYTES
from core.errors import AdminError
from core.http import parse_json_object, run_post_endpoint, verify_bearer_claims


def require_admin(req: https_fn.Request, *, permission: str | None = None, role: str | None = None) -> dict:
    """Verifies the Bearer ID token (with revocation check) and enforces `admin`, the staff `role`, or `permission`."""
    claims = verify_bearer_claims(req, check_revoked=True, error_cls=AdminError)
    if claims.get("admin") is True or (role and claims.get(role) is True):
        return claims
    perms = claims.get("permissions")
    if permission and isinstance(perms, list) and permission in perms:
        return claims
    raise AdminError(403, "Admin access required.")


def run(req: https_fn.Request, handler: Callable[[dict], dict], *, permission: str | None = None) -> https_fn.Response:
    """Executes an admin POST handler behind auth, size, JSON validation, and uniform error responses."""

    def handle() -> dict:
        require_admin(req, permission=permission)
        body = parse_json_object(req, allow_empty=True)
        return handler(body)

    return run_post_endpoint(req, max_body_bytes=MAX_BODY_BYTES, label="admin function", handler=handle)


def run_with_actor(
    req: https_fn.Request,
    handler: Callable[[dict, dict], tuple[dict, int] | dict],
    *,
    permission: str | None = None,
    role: str | None = None,
) -> https_fn.Response:
    """Executes an admin POST handler, passing verified actor `claims` alongside the parsed JSON body."""

    def handle() -> dict:
        claims = require_admin(req, permission=permission, role=role)
        body = parse_json_object(req, allow_empty=True)
        return handler(body, claims)

    return run_post_endpoint(req, max_body_bytes=MAX_BODY_BYTES, label="admin function", handler=handle)
