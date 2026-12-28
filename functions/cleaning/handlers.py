"""HTTPS entry point for room service staff submitting a cleaned room."""

from firebase_admin import firestore
from firebase_functions import https_fn

from admin.guard import run_with_actor
from cleaning import service
from core.config import POST_ONLY_CORS
from core.enums import Permission, UserRole


@https_fn.on_request(cors=POST_ONLY_CORS)
def submit_cleaning(req: https_fn.Request) -> https_fn.Response:
    return run_with_actor(
        req,
        lambda body, claims: (service.submit_cleaning(firestore.client(), body, claims), 201),
        permission=Permission.ROOM_SERVICE_CHARGES.value,
        role=UserRole.ROOM_SERVICE.value,
    )
