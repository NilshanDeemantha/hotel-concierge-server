"""Unit tests for pure utility modules, StrEnums, domain constants, and core HTTP helpers."""

import json
from datetime import date, datetime, timezone

from admin import constants as admin_constants
from bookings import constants as booking_constants
from concierge import constants as concierge_constants
from concierge.prompts import SECTIONS_DIR, SYSTEM_PROMPT, load_system_prompt
from core.config import AMENITIES, DEFAULT_AMENITIES_BY_ROOM_TYPE, HOTEL_TIMEZONE, ROOM_TYPES
from core.enums import (
    ROOM_TYPE_DEFAULT_AMENITIES,
    Amenity,
    AvailabilityStatus,
    BaseStrEnum,
    BookingStatus,
    Collection,
    Course,
    DiningService,
    HotelTopic,
    Meal,
    PromptSection,
    RoomType,
    StripeEventType,
    default_amenities_for,
)
from core.http import client_ip
from dining import constants as dining_constants
from payments import constants as payment_constants
from users import constants as user_constants
from utils.datetime_utils import (
    expand_nights,
    format_hotel_time,
    format_long_date,
    parse_hotel_moment,
    parse_iso_date,
)
from utils.formatting import format_lkr, pluralize
from utils.rate_limit import SlidingWindowRateLimiter
from utils.text_utils import clean_single_line, collapse_whitespace, fuzzy_find, normalize_key, stable_sha1_id


def test_datetime_helpers():
    assert parse_iso_date("2026-12-20") == date(2026, 12, 20)
    assert parse_iso_date("2026-02-30") is None
    assert parse_iso_date("20-12-2026") is None
    assert parse_iso_date(None) is None

    assert expand_nights(date(2026, 12, 30), date(2027, 1, 2)) == [
        date(2026, 12, 30),
        date(2026, 12, 31),
        date(2027, 1, 1),
    ]
    assert parse_hotel_moment("2026-12-20", "", "14:00") == datetime(2026, 12, 20, 14, 0, tzinfo=HOTEL_TIMEZONE)
    assert parse_hotel_moment("invalid", "14:00", "14:00") is None
    assert format_long_date("2026-12-05") == "5 December 2026"
    assert format_hotel_time(datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)) == "15:30 on 1 December 2026 (Sri Lanka time)"


def test_text_helpers_and_fuzzy_find():
    assert normalize_key("Crème brûlée!") == "creme brulee"
    assert clean_single_line("  no\x00\n onion \t please  ", 20) == "no onion please"
    assert collapse_whitespace("  a   b\nc ", 3) == "a b"
    assert len(stable_sha1_id("m1", "r1", "2026-12-20", length=20)) == 20
    assert stable_sha1_id("a", "b") == stable_sha1_id("a", "b")

    pool = [("1", "Crab cakes"), ("2", "Crab curry"), ("3", "Beef steak")]
    match, unsure = fuzzy_find("beef stake", pool, get_id=lambda x: x[0], get_name=lambda x: x[1])
    assert match == ("3", "Beef steak") and unsure == []

    match, unsure = fuzzy_find("1", pool, get_id=lambda x: x[0], get_name=lambda x: x[1])
    assert match == ("1", "Crab cakes") and unsure == []


def test_formatting_helpers():
    assert format_lkr(96000) == "LKR 96,000"
    assert pluralize(1, "night") == "night"
    assert pluralize(3, "night") == "nights"
    assert pluralize(2, "dish", "dishes") == "dishes"


def test_sliding_window_rate_limiter_enforces_per_key_and_global_caps():
    limiter = SlidingWindowRateLimiter(window_seconds=60, max_per_key=2, max_total=3)
    assert limiter.allow("ip1", now=100) is True
    assert limiter.allow("ip1", now=101) is True
    assert limiter.allow("ip1", now=102) is False  # per-key cap
    assert limiter.allow("ip2", now=102) is True   # global count = 3
    assert limiter.allow("ip3", now=103) is False  # global cap
    assert limiter.allow("ip1", now=161) is True   # window rolled over
    limiter.reset()
    assert limiter.allow("ip1", now=161) is True


def test_client_ip_extracts_last_forwarded_entry():
    assert client_ip("10.0.0.1, 203.0.113.42") == "203.0.113.42"
    assert client_ip(None) == "unknown"


def test_base_str_enum_helpers_and_string_interoperability():
    expected_room_types = (
        "Standard Room",
        "Deluxe Room",
        "Deluxe Suite",
        "Premium Room",
        "Premium Suite",
        "Luxury Room",
        "Luxury Suite",
        "Family Suite",
        "Villa",
    )
    assert issubclass(RoomType, BaseStrEnum)
    assert RoomType.values() == expected_room_types
    assert RoomType.value_list() == list(expected_room_types)
    assert RoomType.STANDARD_ROOM == "Standard Room"
    assert RoomType.VILLA == "Villa"
    assert f"room:{RoomType.DELUXE_ROOM}" == "room:Deluxe Room"
    assert json.dumps({"status": BookingStatus.CONFIRMED}) == '{"status": "confirmed"}'
    assert "breakfast" in Meal
    assert "brunch" not in Meal
    assert None not in Meal


def test_config_and_domain_constants_stay_aligned_with_enums():
    assert ROOM_TYPES == RoomType.values()
    assert AMENITIES == Amenity.values()
    assert set(ROOM_TYPE_DEFAULT_AMENITIES) == set(RoomType)
    assert set(DEFAULT_AMENITIES_BY_ROOM_TYPE) == set(ROOM_TYPES)
    for room_type in RoomType:
        defaults = default_amenities_for(room_type)
        assert len(defaults) == len(set(defaults))
        assert all(item in AMENITIES for item in defaults)
        assert not (Amenity.NON_SMOKING in defaults and Amenity.SMOKING_ALLOWED in defaults)
    assert Amenity.PRIVATE_PLUNGE_POOL in default_amenities_for(RoomType.VILLA)
    assert Amenity.PRIVATE_TERRACE in default_amenities_for(RoomType.STANDARD_ROOM)
    assert Amenity.CONNECTING_ROOMS in default_amenities_for(RoomType.FAMILY_SUITE)
    assert admin_constants.AVAILABILITY_STATUSES == AvailabilityStatus.values()
    assert dining_constants.MEALS == Meal.values()
    assert tuple(dining_constants.COURSES) == Course.values()
    assert tuple(dining_constants.SERVICES) == DiningService.values()
    assert tuple(dining_constants.MEAL_HOURS) == Meal.values()
    assert concierge_constants.HOTEL_TOPICS == HotelTopic.values()
    assert set(concierge_constants.PROMPT_SECTIONS + concierge_constants.WHATSAPP_PROMPT_SECTIONS) == set(PromptSection.values())
    assert set(payment_constants.PAID_WEBHOOK_EVENTS + payment_constants.FAILED_WEBHOOK_EVENTS) == set(
        StripeEventType.values()
    )
    assert booking_constants.MAX_BOOKING_NIGHTS > 0 and user_constants.MAX_PER_IP > 0
    assert Collection.BOOKINGS == "bookings" and Collection.DINING_REQUESTS == "diningRequests"


def test_markdown_prompt_sections_exist_and_render_cleanly():
    for section in PromptSection:
        section_file = SECTIONS_DIR / f"{section}.md"
        assert section_file.is_file() and section_file.read_text(encoding="utf-8").strip()
    rendered = load_system_prompt()
    assert rendered == SYSTEM_PROMPT
    assert "${" not in rendered
