"""Constants for stay limits, photo delivery caps, and guest booking quotas."""

from core.config import ROOM_PHOTO_URL_PREFIX

MAX_BOOKING_NIGHTS = 14
MAX_DAYS_AHEAD = 365
MAX_UPCOMING_PER_GUEST = 3
MAX_PHOTOS_PER_REPLY = 4
MAX_AVAILABILITY_NOTE_CHARS = 200

PHOTO_URL_PREFIXES = (ROOM_PHOTO_URL_PREFIX,)
