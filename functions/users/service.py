"""Guest account provisioning and sign-up rate limiting."""

from firebase_admin import auth, firestore

from core.errors import SignupError
from repositories.users_repo import create_user_profile_and_conversation
from users.constants import MAX_PER_IP, MAX_TOTAL, WINDOW_SECONDS
from utils.rate_limit import SlidingWindowRateLimiter

# In-memory sliding window is acceptable while Cloud Functions max_instances=1.
signup_rate_limiter = SlidingWindowRateLimiter(
    window_seconds=WINDOW_SECONDS,
    max_per_key=MAX_PER_IP,
    max_total=MAX_TOTAL,
)


def check_rate_limit(ip: str, now: float | None = None) -> None:
    """Enforces per-IP and global hourly sign-up quotas, raising SignupError(429) if exceeded."""
    if not signup_rate_limiter.allow(ip, now=now):
        raise SignupError(429, "Too many sign-ups. Please try again in an hour.")


def create_account(details: dict[str, str]) -> str:
    """Creates Firebase Auth account, `users/{uid}` profile, and initial conversation atomically."""
    try:
        user = auth.create_user(
            email=details["email"],
            password=details["password"],
            display_name=details["name"],
        )
    except auth.EmailAlreadyExistsError:
        raise SignupError(409, "An account with this email already exists. Try logging in.")

    try:
        create_user_profile_and_conversation(
            firestore.client(),
            user.uid,
            name=details["name"],
            phone=details["phone"],
        )
    except Exception:
        auth.delete_user(user.uid)
        raise

    return user.uid
