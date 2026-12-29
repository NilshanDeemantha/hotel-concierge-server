"""Room discovery, photos, transactional booking, and booking tool tests."""

from datetime import date, datetime, timezone
from unittest.mock import patch

import pytest

from bookings import catalog, messages as booking_messages, service as booking_service, validation as booking_validation
from bookings.constants import ROOM_NUMBER_IN_TEXT_RE
from concierge.runtime.effects import ReplyEffects
from concierge.tools import ToolContext, make_tools
from core.errors import BookingError
from fakes import Db, Store, retrying
from payments import config as pay_config
from repositories import rooms_repo

ROOM = {
    "number": "202",
    "name": "Ocean Breeze",
    "type": "Deluxe Room",
    "price": 32000,
    "maxGuests": 3,
    "active": True,
    "amenities": ["Sea view", "Wi-Fi"],
    "checkIn": "14:00",
    "checkOut": "11:00",
    "notice": "",
}


@pytest.fixture
def world():
    store = Store()
    store.put("rooms/r1", ROOM)
    store.put("rooms/r2", {**ROOM, "number": "101", "name": "Palm Terrace", "type": "Standard Room", "price": 18500})
    store.put("rooms/r3", {**ROOM, "number": "999", "active": False})
    store.put("users/u1", {"name": "Amara Perera"})
    store.put("users/u2", {"name": "Daniel Fernando"})
    with (
        patch.object(booking_validation, "today", return_value=date(2026, 11, 1)),
        patch.object(booking_service, "today", return_value=date(2026, 11, 1)),
        patch.object(booking_service.firestore, "transactional", retrying),
        patch.object(booking_service.firestore, "SERVER_TIMESTAMP", "NOW"),
    ):
        yield store, Db(store)


def book(db, uid="u1", msg="m1", room="r1", a="2026-12-20", b="2026-12-23"):
    return booking_service.book_room(
        db,
        uid=uid,
        conversation_id="c-" + uid,
        message_id=msg,
        room_id=room,
        check_in=a,
        check_out=b,
        adults=2,
        children=1,
    )


def test_a_booking_saves_who_is_staying_and_needs_a_sensible_party(world):
    _, db = world
    made = book(db)
    assert made["adults"] == 2 and made["children"] == 1 and booking_messages.party_text(made) == "2 adults and 1 child"
    assert booking_messages.party_text({"adults": 1}) == "1 adult" and booking_messages.party_text({}) == ""
    for adults, children in ((0, 0), (7, 0), (1, -1), (None, 0), (1, 9), (True, 0)):
        with pytest.raises(BookingError):
            booking_service.book_room(
                db,
                uid="u2",
                conversation_id="c",
                message_id="mx",
                room_id="r2",
                check_in="2026-12-20",
                check_out="2026-12-21",
                adults=adults,
                children=children,
            )


def test_list_rooms_groups_active_rooms_by_type(world):
    _, db = world
    types = catalog.list_rooms(db)["roomTypes"]
    assert set(types) == {"Deluxe Room", "Standard Room"}
    room = types["Deluxe Room"][0]
    assert room["pricePerNightLKR"] == 32000 and room["features"] == ["Sea view", "Wi-Fi"] and room["checkInTime"] == "14:00"


def test_find_rooms_hides_taken_nights_and_prices_the_stay(world):
    _, db = world
    free = catalog.find_rooms(db, "2026-12-20", "2026-12-23")
    assert {r["roomId"] for r in free["freeRooms"]} == {"r1", "r2"}
    assert free["nights"] == 3 and {r["roomId"]: r["totalLKR"] for r in free["freeRooms"]}["r1"] == 96000
    book(db)
    assert {r["roomId"] for r in catalog.find_rooms(db, "2026-12-22", "2026-12-24")["freeRooms"]} == {"r2"}
    assert {r["roomId"] for r in catalog.find_rooms(db, "2026-12-23", "2026-12-24")["freeRooms"]} == {"r1", "r2"}
    assert [r["roomId"] for r in catalog.find_rooms(db, "2026-12-20", "2026-12-23", "standard room")["freeRooms"]] == ["r2"]


def test_find_rooms_matches_a_room_number_or_name_and_refuses_an_unknown_one(world, capsys):
    _, db = world
    for wanted in ("Room 202", "202", "ocean breeze", "Deluxe Room", "deluxe"):
        assert [r["roomId"] for r in catalog.find_rooms(db, "2026-12-20", "2026-12-23", wanted)["freeRooms"]] == ["r1"]
    check = {f.__name__: f for f in make_tools(ToolContext("u1", "c1", "m1", db_factory=lambda: db))}["check_availability"]
    assert 'No room or room type is called "Penthouse"' in check("2026-12-20", "2026-12-23", "Penthouse")["error"]
    assert "xenia check_availability: 2026-12-20..2026-12-23 type='Penthouse' guests=0" in capsys.readouterr().out
    book(db)  # a known room that is taken is simply not free, not an error
    assert catalog.find_rooms(db, "2026-12-21", "2026-12-22", "202")["freeRooms"] == []


def test_find_rooms_checks_across_a_month_end(world):
    _, db = world
    book(db, a="2026-12-31", b="2027-01-02")
    assert {r["roomId"] for r in catalog.find_rooms(db, "2027-01-01", "2027-01-03")["freeRooms"]} == {"r2"}


@pytest.mark.parametrize("a,b,why", [
    ("2026-10-30", "2026-11-02", "past"),
    ("2026-12-20", "2026-12-20", "same day"),
    ("2026-12-20", "2026-12-19", "backwards"),
    ("2026-12-01", "2026-12-20", "too long"),
    ("2028-01-01", "2028-01-03", "too far ahead"),
    ("soon", "later", "not dates"),
])
def test_bad_stays_are_refused(world, a, b, why):
    _, db = world
    with pytest.raises(BookingError):
        catalog.find_rooms(db, a, b)
    with pytest.raises(BookingError):
        book(db, a=a, b=b)


def test_book_room_saves_booking_and_marks_every_night(world):
    store, db = world
    made = book(db)
    assert made["status"] == "payment_pending" and made["reference"].startswith("TB-") and made["totalLKR"] == 96000
    assert made["paymentDeadline"] > datetime.now(timezone.utc) and made["bookingId"]
    saved = store.docs[f"bookings/{booking_service.booking_id('m1', 'r1', '2026-12-20', '2026-12-23')}"]
    assert saved["uid"] == "u1" and saved["guestName"] == "Amara Perera" and saved["createdAt"] == "NOW"
    days = store.docs["availability/r1_2026-12"]["days"]
    assert set(days) == {"20", "21", "22"} and all(d["status"] == "booked" for d in days.values())
    assert {d["bookingId"] for d in days.values()} == {made["bookingId"]}
    assert made["reference"] in days["20"]["note"] and "Amara Perera" in days["20"]["note"]


def test_the_same_message_cannot_book_twice(world):
    store, db = world
    first, again = book(db), book(db)
    assert again["alreadyBooked"] and again["reference"] == first["reference"]
    assert sum(p.startswith("bookings/") for p in store.docs) == 1


def test_a_taken_night_stops_the_whole_booking(world):
    store, db = world
    book(db)
    with pytest.raises(BookingError) as e:
        book(db, uid="u2", msg="m2", a="2026-12-22", b="2026-12-25")
    assert "2026-12-22" in e.value.message
    assert set(store.docs["availability/r1_2026-12"]["days"]) == {"20", "21", "22"}
    assert sum(p.startswith("bookings/") for p in store.docs) == 1


def test_two_guests_booking_the_same_room_at_once_only_one_wins(world):
    store, db = world
    store.before_commit = lambda: store.put(
        "availability/r1_2026-12",
        {"roomId": "r1", "month": "2026-12", "days": {"21": {"status": "booked"}}},
    )
    with pytest.raises(BookingError) as e:
        book(db)
    assert "2026-12-21" in e.value.message
    assert not any(p.startswith("bookings/") for p in store.docs)


def test_inactive_missing_and_unknown_rooms_cannot_be_booked(world):
    _, db = world
    for room in ("r3", "nope"):
        with pytest.raises(BookingError):
            book(db, room=room)


def test_a_guest_cannot_hold_more_than_the_cap(world):
    _, db = world
    with patch.object(pay_config, "MAX_PENDING_PER_GUEST", 99):
        _cap(db)


def test_a_guest_cannot_hold_more_unpaid_bookings_than_the_pending_cap(world):
    store, db = world
    for i in range(pay_config.MAX_PENDING_PER_GUEST):
        book(db, msg=f"p{i}", room="r1" if i % 2 == 0 else "r2", a=f"2026-12-{10 + i * 3}", b=f"2026-12-{12 + i * 3}")
    with pytest.raises(BookingError) as e:
        book(db, msg="one-more", room="r2", a="2027-02-01", b="2027-02-03")
    assert "waiting for payment" in e.value.message
    for path, data in store.docs.items():
        if path.startswith("bookings/"):
            store.put(path, {**data, "status": "confirmed"})
    assert book(db, msg="after-paying", room="r2", a="2027-02-01", b="2027-02-03")["status"] == "payment_pending"
    for path, data in store.docs.items():
        if path.startswith("bookings/"):
            store.put(path, {**data, "status": "cancelled"})
    assert book(db, msg="after-cancel", room="r1", a="2027-03-01", b="2027-03-02")


def _cap(db):
    for i in range(booking_service.MAX_UPCOMING_PER_GUEST):
        book(db, msg=f"m{i}", room="r1" if i % 2 == 0 else "r2", a=f"2026-12-{10 + i * 3}", b=f"2026-12-{12 + i * 3}")
    with pytest.raises(BookingError):
        book(db, msg="more", room="r2", a="2027-02-01", b="2027-02-03")
    assert book(db, uid="u2", msg="other", room="r2", a="2027-02-01", b="2027-02-03")["guestName"] == "Daniel Fernando"


def test_confirmation_text_has_the_exact_details(world):
    _, db = world
    text = booking_messages.confirmation_text(book(db))
    for part in (
        "TB-", "Ocean Breeze", "room 202", "2 adults and 1 child", "3 nights", "20 December 2026", "23 December 2026",
        "LKR 96,000", "LKR 32,000 per night", "from 14:00", "by 11:00", "reserved",
        "will be confirmed when you pay", "Sri Lanka time", "cancelled automatically",
    ):
        assert part in text


def test_tools_never_raise_and_booking_needs_the_guests_yes(world):
    _, db = world
    effects = ReplyEffects()
    readback = [
        {"role": "user", "content": "yes"},
        {"role": "assistant", "content": "Room 202 from 20 to 23 December for 2 adults and 1 child: LKR 96,000 in total. Shall I book it?"},
    ]
    with patch("concierge.tools.booking_tools.chat.recent_messages", return_value=readback):
        tools_map = {f.__name__: f for f in make_tools(ToolContext("u1", "c1", "m1", effects=effects, db_factory=lambda: db))}
        assert set(tools_map) == {
            "get_hotel_info", "list_rooms", "show_room_photos", "check_availability", "create_booking",
            "send_payment_link", "check_cancellation", "cancel_booking", "update_room_request", "send_menu", "list_menu_dishes",
            "check_dining_order", "place_dining_request", "update_dining_request", "cancel_dining_request",
            "send_spa_menu", "remember_guest_note", "escalate_to_staff",
        }
        assert "error" in tools_map["create_booking"]("r1", "2026-12-20", "2026-12-23", 2, 1, False) and not effects.booked
        assert "error" in tools_map["check_availability"]("2026-12-23", "2026-12-20")
        ok = tools_map["create_booking"]("202", "2026-12-20", "2026-12-23", 2, 1, True)
        assert ok["reserved"] and "payBy" in ok and len(effects.booked) == 1
        tools_map["create_booking"]("Ocean Breeze", "2026-12-20", "2026-12-23", 2, 1, True)
        assert len(effects.booked) == 1

        taken = {f.__name__: f for f in make_tools(ToolContext("u2", "c2", "m2", db_factory=lambda: db))}["create_booking"]("202", "2026-12-21", "2026-12-22", 1, 0, True)
        assert "error" in taken
        assert "error" in {f.__name__: f for f in make_tools(ToolContext("u2", "c2", "m3", db_factory=lambda: db))}["create_booking"]("999", "2026-12-21", "2026-12-22", 1, 0, True)
        assert "error" in {f.__name__: f for f in make_tools(ToolContext("u2", "c2", "m4", db_factory=lambda: db))}["create_booking"]("", "2026-12-21", "2026-12-22", 1, 0, True)

    with patch("concierge.tools.guarded.firestore.client", side_effect=RuntimeError("down")):
        assert "error" in {f.__name__: f for f in make_tools(ToolContext("u1", "c1", "m9"))}["list_rooms"]()


def test_a_booking_needs_a_read_back_of_this_room_dates_party_and_total_first(world, capsys):
    store, db = world
    full = "Room 202 from 20 to 23 December for 2 adults and no children: LKR 96,000 in total. Shall I book it?"
    assert booking_validation.read_back_problem(full, "202", "2026-12-20", "2026-12-23", 0) == ""
    comma = "Shall I book the Ocean Breeze, room 202, for 2 adults and 1 child from 2026-12-20 to 2026-12-23 at 96,000 LKR?"
    assert booking_validation.read_back_problem(comma, "202", "2026-12-20", "2026-12-23", 1) == ""
    assert ROOM_NUMBER_IN_TEXT_RE.findall("room 202, then 85,600 LKR, 1,200,000 or 101.") == ["202", "101"]
    adults_only = "Room 202 for 2 adults, B&B, 20 to 23 December: LKR 96,000 in total. Shall I book it?"
    assert booking_validation.read_back_problem(adults_only, "202", "2026-12-20", "2026-12-23", 0) == ""
    assert booking_validation.read_back_problem(adults_only, "202", "2026-12-20", "2026-12-23", 1).startswith("Not yet")
    for text in (
        "",
        "Which room and how many adults and children? Room 202 is LKR 32,000, room 101 LKR 18,500, 20 to 23 December",
        "Room 202, 20 to 23 December, LKR 96,000. Shall I book it?",  # no word about who is staying
        "Room 101 from 20 to 23 December for 2 adults and 1 child: LKR 96,000",
        "Room 202 for 2 adults and 1 child: LKR 96,000 in total",  # no dates
    ):
        assert booking_validation.read_back_problem(text, "202", "2026-12-20", "2026-12-23", 1).startswith("Not yet")

    no_readback = [{"role": "assistant", "content": "Which room?"}, {"role": "user", "content": "just book it"}]
    with patch("concierge.tools.booking_tools.chat.recent_messages", return_value=no_readback):
        create_booking = {f.__name__: f for f in make_tools(ToolContext("u1", "c1", "mq", db_factory=lambda: db))}["create_booking"]
        asked = create_booking("202", "2026-12-20", "2026-12-23", 2, 0, True)
    assert asked["reserved"] is False and asked["error"].startswith("Not yet: nothing was booked")
    assert "never say it is taken or no longer available" in asked["error"]
    assert not [k for k in store.docs if k.startswith("bookings/")]
    assert "xenia tool refused: Not yet" in capsys.readouterr().out


def test_resolve_room_by_number_name_or_id_and_only_active_rooms(world):
    _, db = world
    assert [rooms_repo.resolve_active_room_id(db, x) for x in ("202", " r1 ", "ocean breeze", "101")] == ["r1", "r1", "r1", "r2"]
    for bad in ("999", "nope", ""):
        with pytest.raises(BookingError):
            rooms_repo.resolve_active_room_id(db, bad)
    db.store.put("rooms/r4", {**ROOM, "number": "303", "name": "Ocean Breeze"})
    with pytest.raises(BookingError) as e:
        rooms_repo.resolve_active_room_id(db, "Ocean Breeze")
    assert "room number" in e.value.message
    assert rooms_repo.resolve_active_room_id(db, "303") == "r4"


BUCKET = "https://firebasestorage.googleapis.com/v0/b/thambili-bay-concierge.firebasestorage.app/o/rooms%2Fr1%2F"


def photos(n, extra=()):
    return [f"{BUCKET}p{i}.jpg?alt=media&token=t" for i in range(n)] + list(extra)


def test_room_photos_are_limited_only_from_our_bucket_and_never_repeated(world):
    store, db = world
    store.put("rooms/r1", {**ROOM, "photos": photos(7, ["https://evil.example/x.jpg", "http://insecure", 5])})
    first = catalog.room_photos(db, "202")
    assert first["urls"] == photos(4) and first["total"] == 7 and first["remaining"] == 3 and first["number"] == "202"
    more = catalog.room_photos(db, "202", set(first["urls"]))
    assert more["urls"] == photos(7)[4:] and more["remaining"] == 0
    with pytest.raises(BookingError):
        catalog.room_photos(db, "202", set(photos(7)))
    with pytest.raises(BookingError):
        catalog.room_photos(db, "101")
    with pytest.raises(BookingError):
        catalog.room_photos(db, "999")


def test_show_room_photos_tool_collects_urls_for_the_answer_and_never_raises(world):
    store, db = world
    store.put("rooms/r1", {**ROOM, "photos": photos(6)})
    effects = ReplyEffects()
    tools_map = {f.__name__: f for f in make_tools(ToolContext("u1", "c1", "m1", effects=effects, db_factory=lambda: db))}
    got = tools_map["show_room_photos"]("202")
    assert got == {"sent": 4, "room": "Ocean Breeze", "number": "202", "morePhotosAvailable": 2}
    assert effects.images == photos(4)
    tools_map["show_room_photos"]("202")
    assert effects.images == photos(6)
    assert "error" in tools_map["show_room_photos"]("202")
    earlier = frozenset(photos(2))
    only = {f.__name__: f for f in make_tools(ToolContext("u1", "c1", "m2", already_sent_images=earlier, db_factory=lambda: db))}["show_room_photos"]("202")
    assert only["sent"] == 4
    assert "error" in tools_map["show_room_photos"]("nope")

    with patch("concierge.tools.guarded.firestore.client", side_effect=RuntimeError("down")):
        assert "error" in {f.__name__: f for f in make_tools(ToolContext("u1", "c1", "m9"))}["show_room_photos"]("202")


def test_a_room_whose_discount_was_removed_is_listed_and_booked_at_full_price(world):
    store, db = world
    store.put("rooms/r1", {**ROOM, "price": 34005, "discountPercent": 0, "discountedPrice": 34005, "halfBoardMealPrice": 5500})
    listed = catalog.list_rooms(db)["roomTypes"]["Deluxe Room"][0]
    assert listed["pricePerNightLKR"] == 34005 and listed["halfBoardPricePerNightLKR"] == 39505
    assert "discountPercent" not in listed and "originalPricePerNightLKR" not in listed
    assert book(db)["totalLKR"] == 34005 * 3


def test_discounted_room_prices_flow_through_catalog_and_bookings(world):
    store, db = world
    store.put(
        "rooms/r1",
        {
            **ROOM,
            "price": 34005,
            "discountPercent": 15,
            "discountedPrice": 28904,
            "halfBoardMealPrice": 5500,
            "fullBoardMealPrice": 10000,
            "halfBoardPrice": 34404,
            "fullBoardPrice": 38904,
        },
    )
    listed = catalog.list_rooms(db)["roomTypes"]["Deluxe Room"][0]
    assert listed["pricePerNightLKR"] == 28904
    assert listed["originalPricePerNightLKR"] == 34005
    assert listed["discountPercent"] == 15
    assert listed["halfBoardMealPriceLKR"] == 5500
    assert listed["halfBoardPricePerNightLKR"] == 34404
    assert listed["fullBoardMealPriceLKR"] == 10000
    assert listed["fullBoardPricePerNightLKR"] == 38904

    free = catalog.find_rooms(db, "2026-12-20", "2026-12-23")
    r1 = next(item for item in free["freeRooms"] if item["roomId"] == "r1")
    assert r1["pricePerNightLKR"] == 28904
    assert r1["halfBoardPricePerNightLKR"] == 34404
    assert r1["fullBoardPricePerNightLKR"] == 38904
    assert r1["totalLKR"] == 28904 * 3
    assert r1["halfBoardTotalLKR"] == 34404 * 3
    assert r1["fullBoardTotalLKR"] == 38904 * 3

    made = book(db)
    assert made["mealPlan"] == "BB"
    assert made["pricePerNightLKR"] == 28904
    assert made["totalLKR"] == 28904 * 3
    assert "Bed & Breakfast" in booking_messages.confirmation_text(made)

    hb = booking_service.book_room(
        db,
        uid="u1",
        conversation_id="c1",
        message_id="m-hb",
        room_id="r1",
        check_in="2026-12-24",
        check_out="2026-12-26",
        adults=2,
        children=0,
        meal_plan="HB",
    )
    assert hb["mealPlan"] == "HB"
    assert hb["pricePerNightLKR"] == 34404
    assert hb["totalLKR"] == 34404 * 2
    assert "Half Board" in booking_messages.confirmation_text(hb)

    fb = booking_service.book_room(
        db,
        uid="u2",
        conversation_id="c2",
        message_id="m-fb",
        room_id="r1",
        check_in="2026-12-27",
        check_out="2026-12-29",
        adults=2,
        children=0,
        meal_plan="Full Board",
    )
    assert fb["mealPlan"] == "FB"
    assert fb["pricePerNightLKR"] == 38904
    assert fb["totalLKR"] == 38904 * 2
    assert "Full Board" in booking_messages.confirmation_text(fb)

    with pytest.raises(BookingError):
        booking_service.book_room(
            db,
            uid="u2",
            conversation_id="c2",
            message_id="m-bad",
            room_id="r1",
            check_in="2026-12-30",
            check_out="2026-12-31",
            adults=2,
            children=0,
            meal_plan="all-inclusive",
        )


def test_room_max_guests_filters_availability_and_blocks_over_capacity_bookings(world):
    store, db = world
    store.put("rooms/r1", {**ROOM, "maxGuests": 2})
    store.put("rooms/r2", {**ROOM, "number": "801", "name": "Room 801", "type": "Villa", "price": 145000, "maxGuests": 6})

    for_two = catalog.find_rooms(db, "2026-12-20", "2026-12-22", guests=2)["freeRooms"]
    assert {r["roomId"] for r in for_two} == {"r1", "r2"}
    for_five = catalog.find_rooms(db, "2026-12-20", "2026-12-22", guests=5)["freeRooms"]
    assert [r["roomId"] for r in for_five] == ["r2"]
    assert for_five[0]["maxGuests"] == 6

    with pytest.raises(BookingError) as exc:
        booking_service.book_room(
            db,
            uid="u1",
            conversation_id="c1",
            message_id="m-over",
            room_id="r1",
            check_in="2026-12-20",
            check_out="2026-12-22",
            adults=2,
            children=1,
        )
    assert "up to 2 guests" in exc.value.message

    villa = booking_service.book_room(
        db,
        uid="u1",
        conversation_id="c1",
        message_id="m-villa",
        room_id="r2",
        check_in="2026-12-20",
        check_out="2026-12-22",
        adults=4,
        children=2,
    )
    assert villa["adults"] == 4 and villa["children"] == 2
