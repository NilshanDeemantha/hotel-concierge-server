"""GET /health endpoint."""

from firebase_functions import https_fn

from core.http import json_response


@https_fn.on_request()
def health(req: https_fn.Request) -> https_fn.Response:
    """Health check confirming the deployment is up without touching data or secrets."""
    # Not named "healthz": Google's front end reserves that path and returns 404.
    if req.method != "GET":
        return https_fn.Response("Method not allowed", status=405)
    return json_response({"status": "ok"})
