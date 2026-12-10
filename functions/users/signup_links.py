"""One-time sign-up links that let a WhatsApp guest add an email and password to their phone account."""

import hashlib
import re
import secrets
from datetime import date, datetime, time

from firebase_admin import auth, firestore

from core.config import HOTEL_TIMEZONE, SITE_URL
from core.enums import Collection
from core.errors import SignupError
from users.constants import (
    INVITE_DEFAULT_LIFETIME,
    INVITE_MIN_LIFETIME,
    MAX_FAILED_PHONE_ATTEMPTS,
    MIN_PHONE_DIGITS,
)
from utils.datetime_utils import utc_now


def _key(token: str) -> str:
    """Only the hash is stored, so the database never holds a working link."""
    return hashlib.sha256(token.encode()).hexdigest()


def _expiry(until: str | None) -> datetime:
    """End of the `until` day (the stay's check-out) in hotel time, but always at least a day from now."""
    if not until:
        return utc_now() + INVITE_DEFAULT_LIFETIME
    end = datetime.combine(date.fromisoformat(until), time.max, HOTEL_TIMEZONE)
    return max(end, utc_now() + INVITE_MIN_LIFETIME)


def same_phone(stored_digits: str, typed: str) -> bool:
    """True when the typed number is the stored one, with or without +, 00 or a leading 0 instead of the country code."""
    digits = re.sub(r"\D", "", typed).lstrip("0")
    return len(digits) >= MIN_PHONE_DIGITS and stored_digits.endswith(digits)


def issue(db, uid: str, phone_digits: str, until: str | None = None) -> str:
    """Creates a one-time link for `uid` and returns its URL. The token itself is never stored."""
    token = secrets.token_urlsafe(32)
    db.collection(Collection.SIGNUP_LINKS).document(_key(token)).set({
        "uid": uid,
        "phone": phone_digits,
        "expireAt": _expiry(until),
        "failedAttempts": 0,
        "createdAt": firestore.SERVER_TIMESTAMP,
    })
    return f"{SITE_URL}/signup?invite={token}"


def redeem(db, token: str, details: dict[str, str]) -> str:
    """Adds the email and password to the link's phone account, so its bookings and chat stay with it."""
    ref = db.collection(Collection.SIGNUP_LINKS).document(_key(token))
    link = ref.get().to_dict()
    if (
        not link
        or link.get("usedAt")
        or link["expireAt"] <= utc_now()
        or link.get("failedAttempts", 0) >= MAX_FAILED_PHONE_ATTEMPTS
    ):
        raise SignupError(410, "This sign-up link has expired or was already used. Message us on WhatsApp for a new one.")
    if not same_phone(link["phone"], details["phone"]):
        ref.update({"failedAttempts": firestore.Increment(1)})
        raise SignupError(400, "That is not the WhatsApp number you booked with.")
    if auth.get_user(link["uid"]).email:
        raise SignupError(409, "You already have a login. Log in with your email.")
    try:
        auth.update_user(link["uid"], email=details["email"], password=details["password"], display_name=details["name"])
    except auth.EmailAlreadyExistsError:
        raise SignupError(409, "Another account already uses this email. Use a different email.")
    db.collection(Collection.USERS).document(link["uid"]).set({"name": details["name"]}, merge=True)
    ref.update({"usedAt": firestore.SERVER_TIMESTAMP})
    return link["uid"]
