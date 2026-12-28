"""Admin-issued one-time staff sign-up links with role and granular permission assignment."""

from datetime import timedelta
import hashlib
import secrets
import traceback
from urllib.parse import quote

from firebase_admin import auth, firestore

from core.config import HOTEL_NAME, SITE_URL
from core.enums import Collection, Permission, UserRole
from core.errors import AdminError, SignupError
from mail import sender as mail_sender
from users.constants import EMAIL_RE, MAX_EMAIL_CHARS
from utils.datetime_utils import utc_now

STAFF_INVITE_LIFETIME = timedelta(days=7)

ROLE_LABELS: dict[str, str] = {
    UserRole.ADMIN.value: "Admin",
    UserRole.RESTAURANT.value: "Restaurant Kitchen",
    UserRole.ROOM_SERVICE.value: "Room Service",
}


def _key(token: str) -> str:
    """Stores only the SHA-256 hash so raw invite tokens never live in Firestore."""
    return hashlib.sha256(token.encode()).hexdigest()


def normalize_roles(raw_roles: object) -> list[str]:
    """Validates and deduplicates requested `UserRole` values."""
    if raw_roles is None:
        return []
    if not isinstance(raw_roles, list):
        raise AdminError(400, "roles must be a list.")
    valid = set(UserRole.values())
    seen: list[str] = []
    for item in raw_roles:
        if not isinstance(item, str) or item not in valid:
            raise AdminError(400, f"Invalid role: {item!r}.")
        if item not in seen:
            seen.append(item)
    return seen


def normalize_permissions(raw_permissions: object) -> list[str]:
    """Validates and deduplicates requested `Permission` values."""
    if raw_permissions is None:
        return []
    if not isinstance(raw_permissions, list):
        raise AdminError(400, "permissions must be a list.")
    valid = set(Permission.values())
    seen: list[str] = []
    for item in raw_permissions:
        if not isinstance(item, str) or item not in valid:
            raise AdminError(400, f"Invalid permission: {item!r}.")
        if item not in seen:
            seen.append(item)
    return seen


def _send_invite_email(email: str, roles: list[str], permissions: list[str], invite_url: str) -> bool:
    """Emails the one-time staff sign-up link via SMTP; returns False if skipped or delivery fails."""
    role_summary = ", ".join(ROLE_LABELS.get(r, r) for r in roles) if roles else "Custom Permissions"
    perm_line = f"\nExtra permissions: {', '.join(permissions)}" if permissions else ""
    subject = f"{HOTEL_NAME} — Staff Portal Sign-Up Invite ({role_summary})"
    body = (
        f"Hello,\n\n"
        f"An administrator at {HOTEL_NAME} has invited you to create a staff account.\n\n"
        f"Assigned role(s): {role_summary}{perm_line}\n\n"
        f"Use this one-time sign-up link within 7 days to set your password and activate your account:\n"
        f"{invite_url}\n\n"
        f"Make sure to sign up using this email address ({email}). Once created, you can log in anytime.\n\n"
        f"— {HOTEL_NAME}"
    )
    try:
        from mail import config as mail_config

        if not mail_config.SMTP_LOGIN.value or not mail_config.SMTP_PASSWORD.value:
            return False
        mail_sender.send(to=email, subject=subject, text=body)
        return True
    except Exception:
        print(f"Failed to send staff invite email to {email}")
        traceback.print_exc()
        return False


def issue_staff_invite(
    db,
    *,
    email: str,
    roles: list[str],
    permissions: list[str],
    actor_uid: str,
    actor_email: str = "",
) -> dict:
    """Creates a hashed one-time staff invite in `staffInvites` and emails the sign-up link."""
    normalized_email = email.strip().lower()
    if len(normalized_email) > MAX_EMAIL_CHARS or not EMAIL_RE.fullmatch(normalized_email):
        raise AdminError(400, "Enter a valid email address.")
    if not roles and not permissions:
        raise AdminError(400, "Select at least one role or permission.")

    try:
        auth.get_user_by_email(normalized_email)
    except auth.UserNotFoundError:
        pass
    else:
        raise AdminError(
            409,
            "An account with this email already exists. Update their roles or permissions in the user access list below.",
        )

    token = secrets.token_urlsafe(32)
    doc_id = _key(token)
    expire_at = utc_now() + STAFF_INVITE_LIFETIME
    db.collection(Collection.STAFF_INVITES).document(doc_id).set({
        "email": normalized_email,
        "roles": roles,
        "permissions": permissions,
        "invitedByUid": actor_uid,
        "invitedByEmail": actor_email,
        "expireAt": expire_at,
        "createdAt": firestore.SERVER_TIMESTAMP,
    })

    invite_url = f"{SITE_URL}/signup?staffInvite={token}&email={quote(normalized_email)}"
    email_sent = _send_invite_email(normalized_email, roles, permissions, invite_url)

    return {
        "status": "invited",
        "inviteId": doc_id,
        "email": normalized_email,
        "roles": roles,
        "permissions": permissions,
        "inviteUrl": invite_url,
        "emailSent": email_sent,
    }


def redeem_staff_invite(db, token: str, details: dict[str, str]) -> dict:
    """Creates a staff Auth user with the invite's roles & permissions and marks the invite used."""
    ref = db.collection(Collection.STAFF_INVITES).document(_key(token))
    link = ref.get().to_dict()
    if (
        not link
        or link.get("usedAt")
        or link.get("revokedAt")
        or link["expireAt"] <= utc_now()
    ):
        raise SignupError(
            410,
            "This staff sign-up link has expired, was revoked, or was already used. Ask an admin for a new invite.",
        )

    if details["email"] != str(link.get("email", "")).strip().lower():
        # Never name the invited address: a leaked token alone would then be enough to redeem the invite.
        raise SignupError(400, "This invite was sent to a different email address. Sign up with the address that received it.")

    roles: list[str] = [r for r in (link.get("roles") or []) if r in set(UserRole.values())]
    permissions: list[str] = [p for p in (link.get("permissions") or []) if p in set(Permission.values())]

    try:
        user = auth.create_user(
            email=details["email"],
            password=details["password"],
            display_name=details["name"],
        )
    except auth.EmailAlreadyExistsError:
        raise SignupError(409, "An account with this email already exists. Try logging in.")

    claims: dict = {role: True for role in roles}
    if permissions:
        claims["permissions"] = permissions

    try:
        if claims:
            auth.set_custom_user_claims(user.uid, claims)
        db.collection(Collection.USERS).document(user.uid).set({
            "name": details["name"],
            "email": details["email"],
            **({"phone": details["phone"]} if details["phone"] else {}),
            "roles": roles,
            "permissions": permissions,
            "invitedByUid": link.get("invitedByUid", ""),
            "createdAt": firestore.SERVER_TIMESTAMP,
        })
        ref.update({
            "usedAt": firestore.SERVER_TIMESTAMP,
            "redeemedUid": user.uid,
        })
    except Exception:
        auth.delete_user(user.uid)
        raise

    return {"uid": user.uid, "roles": roles, "permissions": permissions}
