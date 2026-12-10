"""Firebase HTTPS entry points for admin dashboard write endpoints."""

from firebase_functions import https_fn

from admin import archive, availability, hand_back, rooms, staff_message
from admin.guard import run
from core.config import POST_ONLY_CORS


@https_fn.on_request(cors=POST_ONLY_CORS)
def admin_save_room(req: https_fn.Request) -> https_fn.Response:
    return run(req, rooms.save_room)


@https_fn.on_request(cors=POST_ONLY_CORS)
def admin_set_availability(req: https_fn.Request) -> https_fn.Response:
    return run(req, availability.set_availability)


@https_fn.on_request(cors=POST_ONLY_CORS)
def admin_send_message(req: https_fn.Request) -> https_fn.Response:
    return run(req, staff_message.send_staff_message)


@https_fn.on_request(cors=POST_ONLY_CORS)
def admin_hand_back(req: https_fn.Request) -> https_fn.Response:
    return run(req, hand_back.hand_back)


@https_fn.on_request(cors=POST_ONLY_CORS)
def admin_archive_conversation(req: https_fn.Request) -> https_fn.Response:
    return run(req, archive.set_archived)
