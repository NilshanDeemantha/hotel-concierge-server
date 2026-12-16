"""Input validation for guest account sign-up."""

from core.config import MAX_GUEST_NAME_CHARS
from core.errors import SignupError
from users.constants import (
    EMAIL_RE,
    MAX_EMAIL_CHARS,
    MAX_INVITE_CHARS,
    MAX_PASSWORD_CHARS,
    MIN_PASSWORD_CHARS,
    PHONE_RE,
)


def validate_signup(data: object) -> dict[str, str]:
    """Validates and normalizes sign-up fields, raising SignupError(400) on invalid input."""
    if not isinstance(data, dict):
        raise SignupError(400, "Send the details as a JSON object.")

    def require_text(field: str) -> str:
        value = data.get(field, "")
        if not isinstance(value, str):
            raise SignupError(400, f"{field} must be text.")
        return value.strip()

    name = require_text("name")
    phone = require_text("phone")
    email = require_text("email").lower()
    password = data.get("password", "")
    invite = require_text("invite")
    staff_invite = require_text("staffInvite")

    if not 1 <= len(name) <= MAX_GUEST_NAME_CHARS:
        raise SignupError(400, f"Enter your name (up to {MAX_GUEST_NAME_CHARS} characters).")
    if len(invite) > MAX_INVITE_CHARS or len(staff_invite) > MAX_INVITE_CHARS:
        raise SignupError(400, "This sign-up link is not valid.")
    if invite and staff_invite:
        raise SignupError(400, "This sign-up link is not valid.")
    if invite and not phone:
        raise SignupError(400, "Enter the WhatsApp number you booked with.")
    if phone and not PHONE_RE.fullmatch(phone):
        raise SignupError(400, "Enter a valid phone number, or leave it empty.")
    if len(email) > MAX_EMAIL_CHARS or not EMAIL_RE.fullmatch(email):
        raise SignupError(400, "Enter a valid email address.")
    if not isinstance(password, str) or not MIN_PASSWORD_CHARS <= len(password) <= MAX_PASSWORD_CHARS:
        raise SignupError(400, f"Use a password of {MIN_PASSWORD_CHARS} to {MAX_PASSWORD_CHARS} characters.")

    return {
        "name": name,
        "phone": phone,
        "email": email,
        "password": password,
        "invite": invite,
        "staffInvite": staff_invite,
    }
