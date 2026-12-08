"""Constants for guest sign-up validation, rate limiting, and endpoint guards."""

import re

MAX_BODY_BYTES = 2048

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^[+0-9 ()-]{6,20}$")

MAX_EMAIL_CHARS = 254
MIN_PASSWORD_CHARS = 8
MAX_PASSWORD_CHARS = 128

WINDOW_SECONDS = 3600
MAX_PER_IP = 5
MAX_TOTAL = 50
