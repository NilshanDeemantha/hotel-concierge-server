"""Admin User Access Management handlers: list users/invites, send role invites, and update roles/permissions."""

from datetime import datetime, timezone

from firebase_admin import auth, firestore

from core.enums import Collection, Permission, UserRole
from core.errors import AdminError
from users.staff_invites import issue_staff_invite, normalize_permissions, normalize_roles
from utils.datetime_utils import utc_now

MAX_USERS_LIST = 200
MAX_INVITES_LIST = 50


def _ts_to_iso(value) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _invite_status(data: dict) -> str:
    if data.get("usedAt"):
        return "used"
    if data.get("revokedAt"):
        return "revoked"
    expire_at = data.get("expireAt")
    if expire_at is not None and expire_at <= utc_now():
        return "expired"
    return "pending"


def list_access(db) -> dict:
    """Returns Firebase Auth users (with separated `roles` and `permissions`) and recent `staffInvites`."""
    valid_roles = set(UserRole.values())
    valid_perms = set(Permission.values())

    users: list[dict] = []
    for user in auth.list_users().iterate_all():
        claims = user.custom_claims or {}
        roles = [role for role in UserRole.values() if claims.get(role) is True]
        raw_perms = claims.get("permissions")
        permissions = [p for p in raw_perms if isinstance(p, str) and p in valid_perms] if isinstance(raw_perms, list) else []
        created_ms = user.user_metadata.creation_timestamp if user.user_metadata else None
        created_iso = (
            datetime.fromtimestamp(created_ms / 1000, tz=timezone.utc).isoformat()
            if isinstance(created_ms, (int, float))
            else None
        )
        users.append({
            "uid": user.uid,
            "email": user.email or "",
            "displayName": user.display_name or "",
            "roles": [r for r in roles if r in valid_roles],
            "permissions": permissions,
            "disabled": bool(user.disabled),
            "createdAt": created_iso,
        })

    users.sort(
        key=lambda u: (
            0 if (u["roles"] or u["permissions"]) else 1,
            (u["email"] or u["displayName"] or u["uid"]).lower(),
        )
    )

    users = users[:MAX_USERS_LIST]  # after sorting staff first, so guests never push staff off the list

    invites: list[dict] = []
    invite_docs = (
        db.collection(Collection.STAFF_INVITES)
        .order_by("createdAt", direction=firestore.Query.DESCENDING)
        .limit(MAX_INVITES_LIST)
        .stream()
    )
    for doc in invite_docs:
        data = doc.to_dict() or {}
        invites.append({
            "inviteId": doc.id,
            "email": data.get("email", ""),
            "roles": data.get("roles") or [],
            "permissions": data.get("permissions") or [],
            "invitedByEmail": data.get("invitedByEmail", ""),
            "status": _invite_status(data),
            "createdAt": _ts_to_iso(data.get("createdAt")),
            "expireAt": _ts_to_iso(data.get("expireAt")),
            "usedAt": _ts_to_iso(data.get("usedAt")),
            "revokedAt": _ts_to_iso(data.get("revokedAt")),
        })

    return {"users": users, "invites": invites}


def invite_staff(db, body: dict, *, actor_uid: str, actor_is_admin: bool, actor_email: str = "") -> dict:
    """Issues a one-time role+permissions sign-up invite link and emails it to the recipient."""
    email = body.get("email", "")
    if not isinstance(email, str):
        raise AdminError(400, "email must be text.")
    roles = normalize_roles(body.get("roles", []))
    permissions = normalize_permissions(body.get("permissions", []))
    if UserRole.ADMIN.value in roles and not actor_is_admin:
        raise AdminError(403, "Only an admin can invite another admin.")
    return issue_staff_invite(
        db,
        email=email,
        roles=roles,
        permissions=permissions,
        actor_uid=actor_uid,
        actor_email=actor_email,
    )


def update_user_access(db, body: dict, *, actor_uid: str, actor_is_admin: bool) -> dict:
    """Updates a user's `roles` and `permissions` custom claims independently and syncs `users/{uid}`."""
    uid = body.get("uid", "")
    if not isinstance(uid, str) or not uid.strip():
        raise AdminError(400, "uid is required.")
    uid = uid.strip()

    roles = normalize_roles(body.get("roles", []))
    permissions = normalize_permissions(body.get("permissions", []))

    try:
        user = auth.get_user(uid)
    except auth.UserNotFoundError:
        raise AdminError(404, "User not found.")

    if uid == actor_uid and UserRole.ADMIN.value not in roles and Permission.ACCESS_MANAGE.value not in permissions:
        raise AdminError(400, "You cannot remove your own admin or access management permission.")

    claims = dict(user.custom_claims or {})
    if not actor_is_admin and (UserRole.ADMIN.value in roles or claims.get(UserRole.ADMIN.value)):
        raise AdminError(403, "Only an admin can change admin access.")
    for role in UserRole.values():
        claims.pop(role, None)
    for role in roles:
        claims[role] = True

    if permissions:
        claims["permissions"] = permissions
    else:
        claims.pop("permissions", None)

    auth.set_custom_user_claims(uid, claims or None)
    auth.revoke_refresh_tokens(uid)

    db.collection(Collection.USERS).document(uid).set(
        {
            "roles": roles,
            "permissions": permissions,
            "updatedAt": firestore.SERVER_TIMESTAMP,
        },
        merge=True,
    )

    return {"status": "updated", "uid": uid, "roles": roles, "permissions": permissions}


def revoke_invite(db, body: dict) -> dict:
    """Revokes a pending `staffInvites` link so it can no longer be redeemed."""
    invite_id = body.get("inviteId", "")
    if not isinstance(invite_id, str) or not invite_id.strip():
        raise AdminError(400, "inviteId is required.")
    ref = db.collection(Collection.STAFF_INVITES).document(invite_id.strip())
    snap = ref.get()
    if not snap.exists:
        raise AdminError(404, "Invite not found.")
    data = snap.to_dict() or {}
    if data.get("usedAt"):
        raise AdminError(409, "This invite has already been used.")
    ref.update({"revokedAt": firestore.SERVER_TIMESTAMP})
    return {"status": "revoked", "inviteId": invite_id.strip()}
