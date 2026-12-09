"""Constants for admin endpoints, room validation, and availability changes."""

import re

from core.enums import Amenity, AvailabilityStatus, RoomType

MAX_BODY_BYTES = 4096

ROOM_NUMBER_RE = re.compile(r"[A-Za-z0-9-]{1,10}")
ROOM_ID_RE = re.compile(r"[A-Za-z0-9]{1,40}")

ROOM_TYPES = RoomType.values()
AMENITIES = Amenity.values()
AVAILABILITY_STATUSES = AvailabilityStatus.values()

MAX_NAME_CHARS = 60
MAX_PRICE_LKR = 10_000_000
MIN_DISCOUNT_PERCENT = 10
MAX_DISCOUNT_PERCENT = 50
MIN_MAX_GUESTS = 1
MAX_MAX_GUESTS = 12
MAX_NOTICE_CHARS = 300
MIN_PHOTOS = 5
MAX_PHOTOS = 10
MAX_PHOTO_URL_CHARS = 500
MAX_AVAILABILITY_NOTE_CHARS = 200
