"""Firebase HTTPS entry points for admin dashboard write endpoints."""

from firebase_admin import firestore
from firebase_functions import https_fn

from admin import access, archive, availability, hand_back, room_requests, rooms, staff_message
from admin.guard import run, run_with_actor
from cleaning import service as cleaning
from core.config import POST_ONLY_CORS
from core.enums import Permission
from mail import config as mail_config


@https_fn.on_request(cors=POST_ONLY_CORS)
def admin_save_room(req: https_fn.Request) -> https_fn.Response:
    return run(req, rooms.save_room, permission=Permission.ROOMS_MANAGE.value)


@https_fn.on_request(cors=POST_ONLY_CORS)
def admin_set_availability(req: https_fn.Request) -> https_fn.Response:
    return run(req, availability.set_availability, permission=Permission.ROOMS_MANAGE.value)


@https_fn.on_request(cors=POST_ONLY_CORS)
def admin_send_message(req: https_fn.Request) -> https_fn.Response:
    return run(req, staff_message.send_staff_message, permission=Permission.CONVERSATIONS_MANAGE.value)


@https_fn.on_request(cors=POST_ONLY_CORS)
def admin_hand_back(req: https_fn.Request) -> https_fn.Response:
    return run(req, hand_back.hand_back, permission=Permission.CONVERSATIONS_MANAGE.value)


@https_fn.on_request(cors=POST_ONLY_CORS)
def admin_archive_conversation(req: https_fn.Request) -> https_fn.Response:
    return run(req, archive.set_archived, permission=Permission.CONVERSATIONS_MANAGE.value)


@https_fn.on_request(cors=POST_ONLY_CORS)
def admin_list_access(req: https_fn.Request) -> https_fn.Response:
    return run(req, lambda _body: access.list_access(firestore.client()), permission=Permission.ACCESS_MANAGE.value)


@https_fn.on_request(cors=POST_ONLY_CORS, secrets=mail_config.SECRETS)
def admin_invite_staff(req: https_fn.Request) -> https_fn.Response:
    return run_with_actor(
        req,
        lambda body, claims: access.invite_staff(
            firestore.client(),
            body,
            actor_uid=claims["uid"],
            actor_is_admin=claims.get("admin") is True,
            actor_email=str(claims.get("email") or ""),
        ),
        permission=Permission.ACCESS_MANAGE.value,
    )


@https_fn.on_request(cors=POST_ONLY_CORS)
def admin_update_user_access(req: https_fn.Request) -> https_fn.Response:
    return run_with_actor(
        req,
        lambda body, claims: access.update_user_access(
            firestore.client(),
            body,
            actor_uid=claims["uid"],
            actor_is_admin=claims.get("admin") is True,
        ),
        permission=Permission.ACCESS_MANAGE.value,
    )


@https_fn.on_request(cors=POST_ONLY_CORS)
def admin_revoke_invite(req: https_fn.Request) -> https_fn.Response:
    return run(
        req,
        lambda body: access.revoke_invite(firestore.client(), body),
        permission=Permission.ACCESS_MANAGE.value,
    )


@https_fn.on_request(cors=POST_ONLY_CORS)
def admin_change_room_request(req: https_fn.Request) -> https_fn.Response:
    return run(req, room_requests.change_room_request, permission=Permission.BOOKINGS_MANAGE.value)


@https_fn.on_request(cors=POST_ONLY_CORS)
def admin_assign_cleaning(req: https_fn.Request) -> https_fn.Response:
    return run_with_actor(req, lambda body, claims: cleaning.assign_cleaning(firestore.client(), body, claims))
