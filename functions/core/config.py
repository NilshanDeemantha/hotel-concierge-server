"""Single source of truth for application-wide configuration, limits, and Firebase constants."""

from datetime import timedelta
from zoneinfo import ZoneInfo

from firebase_functions import options

from core.enums import ROOM_TYPE_DEFAULT_AMENITIES, Amenity, RoomType

HOTEL_NAME = "Thambili Bay Hotel"
REGION = "asia-south1"
HOTEL_TIMEZONE = ZoneInfo("Asia/Colombo")
SITE_URL = "https://thambili-bay-concierge.web.app"
GOOGLE_PLACE_ID = "ChIJiR-8v89z4ToRi-o8ocE9STY"
GOOGLE_REVIEW_URL = f"https://search.google.com/local/writereview?placeid={GOOGLE_PLACE_ID}"

STORAGE_BUCKET = "thambili-bay-concierge.firebasestorage.app"
STORAGE_OBJECT_BASE = f"https://firebasestorage.googleapis.com/v0/b/{STORAGE_BUCKET}/o/"
ROOM_PHOTO_URL_PREFIX = f"{STORAGE_OBJECT_BASE}rooms%2F"
MENU_FILE_URL_PREFIX = f"{STORAGE_OBJECT_BASE}menus%2F"
# Guest voice notes (voice/<uid>/<file>); storage.rules enforces the same size cap.
MAX_VOICE_BYTES = 5 * 1024 * 1024

# Browsers may call the API only from the site itself or local development.
ALLOWED_ORIGINS = [
    SITE_URL,
    "https://thambili-bay-concierge.firebaseapp.com",
    "http://localhost:3000",
    "http://localhost:3001",
]
POST_ONLY_CORS = options.CorsOptions(cors_origins=ALLOWED_ORIGINS, cors_methods=["post"])

# Shared domain defaults (kept in sync with the web app and firestore.rules).
CURRENCY_CODE = "lkr"
CURRENCY_LABEL = "LKR"
DEFAULT_CHECK_IN_TIME = "14:00"
DEFAULT_CHECK_OUT_TIME = "11:00"
MAX_GUEST_NAME_CHARS = 80

# Collection query caps and TTL retention durations.
MAX_ROOMS_QUERY = 200
MAX_MENU_QUERY = 300
MAX_MESSAGE_CHARS = 1000
CHAT_HISTORY_LIMIT = 12
CHAT_RETENTION = timedelta(days=30)
DINING_REQUEST_RETENTION = timedelta(days=90)
MEMORY_RETENTION = timedelta(days=365)

# Derived directly from StrEnums so every array/tuple stays in sync with enum definitions.
ROOM_TYPES = RoomType.values()
AMENITIES = Amenity.values()
DEFAULT_AMENITIES_BY_ROOM_TYPE = {
    room_type.value: tuple(amenity.value for amenity in amenities)
    for room_type, amenities in ROOM_TYPE_DEFAULT_AMENITIES.items()
}
