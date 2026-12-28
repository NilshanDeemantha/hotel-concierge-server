"""Constants for stay limits, party validation, read-back checks, photo caps, and booking quotas."""

import re

from core.config import ROOM_PHOTO_URL_PREFIX

MAX_BOOKING_NIGHTS = 14
MAX_DAYS_AHEAD = 365
MAX_UPCOMING_PER_GUEST = 3
MAX_PHOTOS_PER_REPLY = 4
MAX_AVAILABILITY_NOTE_CHARS = 200
MAX_ROOM_REQUESTS = 10
MAX_REQUEST_CHARS = 80

MAX_ADULTS = 6
MAX_CHILDREN = 6

# Matches 3-digit room numbers standing alone (not inside prices like "96,000"), also before a comma ("room 201, for").
ROOM_NUMBER_IN_TEXT_RE = re.compile(r"(?<!\d)(?<!\d,)\d{3}(?!\d)(?!,\d)")
READ_BACK_REQUIRED_MESSAGE = (
    "Not yet: nothing was booked and the room is NOT reserved, so never tell the guest it is. The room is not "
    "unavailable either: never say it is taken or no longer available. Send the read-back again: "
    "a message that names this one room, the arrival and departure dates, who is staying (adults and children: ask if "
    "any children are joining if they only named adults), and the total price in LKR, and asks them to confirm. Only "
    "after they say yes to that, call create_booking. Do not mention this note."
)

PHOTO_URL_PREFIXES = (ROOM_PHOTO_URL_PREFIX,)
