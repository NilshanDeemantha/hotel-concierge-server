import json
import sys
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from bookings import service as booking_service
from concierge import prompts
from concierge.context import stay as stay_ctx
from concierge.tools import ToolContext, make_tools
from core.config import HOTEL_TIMEZONE
from core.enums import BookingStatus, FolioCategory, ReviewCategory, ReviewOption, UserRole, is_staff_claims
from core.errors import BookingError
from dining import meal_plan, messages as dining_messages, service as dr
from fakes import Db, Store
from payments import refunds
from repositories import bookings_repo
from reviews import service as review_service

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import seed_menu  # noqa: E402

ITEMS = json.loads((Path(seed_menu.__file__).with_name("menu_items.json")).read_text())
RULES_PATH = Path(__file__).resolve().parents[2] / "firestore.rules"
DAY1_MORNING = datetime(2026, 12, 21, 7, 30, tzinfo=HOTEL_TIMEZONE)
DAY1_NOON = datetime(2026, 12, 21, 12, 0, tzinfo=HOTEL_TIMEZONE)
DAY1_EVENING = datetime(2026, 12, 21, 18, 0, tzinfo=HOTEL_TIMEZONE)

BASE_STAY = {
    "uid": "u1",
    "bookingId": "b1",
    "conversationId": "c1",
    "status": BookingStatus.CHECKED_IN.value,
    "reference": "TB-AAAAAA",
    "roomId": "r1",
    "roomNumber": "202",
    "roomName": "Ocean Deluxe",
    "roomType": "Deluxe Room",
    "checkIn": "2026-12-20",
    "checkOut": "2026-12-23",
    "nights": 3,
    "adults": 1,
    "children": 0,
    "mealPlan": "BB",
    "totalLKR": 90000,
    "checkInTime": "14:00",
    "checkOutTime": "11:00",
}


@pytest.fixture
def store():
    s = Store()
    for item in ITEMS:
        s.put(f"menuItems/{seed_menu.doc_id(item)}", {**item, "available": True})
    s.put("bookings/b1", dict(BASE_STAY))
    s.put("users/u1", {"name": "Amara Perera"})
    return s


def place(store, *, at, message_id, meal, dishes, requested_time, service="restaurant"):
    with patch.object(dr, "now", return_value=at):
        return dr.create_request(
            Db(store),
            uid="u1",
            conversation_id="c1",
            message_id=message_id,
            meal=meal,
            dishes=dishes,
            service=service,
            requested_time=requested_time,
        )


def test_checked_in_and_checked_out_statuses_work_across_stay_cancel_and_reviews(store):
    # Checked-in stay is active even earlier on check-in day (e.g. 11:30 am early check-in),
    # whereas an un-checked-in `confirmed` stay is not active until 14:00 checkInTime.
    early_checkin = datetime(2026, 12, 20, 11, 30, tzinfo=HOTEL_TIMEZONE)
    before_checkin_day = datetime(2026, 12, 19, 23, 0, tzinfo=HOTEL_TIMEZONE)
    assert bookings_repo.is_stay_active(store.docs["bookings/b1"], early_checkin) is True
    assert bookings_repo.is_stay_active(store.docs["bookings/b1"], before_checkin_day) is False
    assert bookings_repo.is_stay_active({**BASE_STAY, "status": "confirmed"}, early_checkin) is False

    line = stay_ctx._format_booking_line(store.docs["bookings/b1"], DAY1_EVENING)
    assert "checked in" in line and "staying now" in line

    # Checked-in guest cannot self-cancel online
    with pytest.raises(BookingError, match="already checked in"):
        refunds.quote_for(store.docs["bookings/b1"])
    with pytest.raises(BookingError, match="already checked in"):
        refunds.cancel(Db(store), store.docs["bookings/b1"])

    # Checked-in guest before check-out day without invite cannot review prematurely
    ratings = {cat.value: ReviewOption.EXCELLENT.value for cat in ReviewCategory}
    with pytest.raises(Exception, match="check-out day"):
        review_service.submit_review(
            Db(store),
            uid="u1",
            payload={"bookingId": "b1", "stars": 5, "ratings": ratings, "note": "Early", "message": "Early"},
            today=date(2026, 12, 21),
        )

    # Once checked out, stay is no longer active for dining or self-cancellation, but review is allowed even early
    store.docs["bookings/b1"] = {**BASE_STAY, "status": BookingStatus.CHECKED_OUT.value}
    assert bookings_repo.is_stay_active(store.docs["bookings/b1"], DAY1_EVENING) is False
    with pytest.raises(BookingError, match="already been completed"):
        refunds.quote_for(store.docs["bookings/b1"])

    saved_review = review_service.submit_review(
        Db(store),
        uid="u1",
        payload={"bookingId": "b1", "stars": 5, "ratings": ratings, "note": "Great stay", "message": "Loved it"},
        today=date(2026, 12, 21),
    )
    assert saved_review["stars"] == 5 and "reviews/b1" in store.docs


def test_checkin_and_checkout_date_queries_and_booking_caps_respect_new_statuses(store):
    store.put("bookings/b-conf", {**BASE_STAY, "bookingId": "b-conf", "status": "confirmed"})
    store.put("bookings/b-in", {**BASE_STAY, "bookingId": "b-in", "status": "checked_in"})
    store.put("bookings/b-out", {**BASE_STAY, "bookingId": "b-out", "status": "checked_out"})
    store.put("bookings/b-pend", {**BASE_STAY, "bookingId": "b-pend", "status": "payment_pending"})
    store.put("bookings/b-canc", {**BASE_STAY, "bookingId": "b-canc", "status": "cancelled"})

    # 7 AM check-in reminder only targets `confirmed` (skips already `checked_in` / `checked_out` / `cancelled`)
    checkin_ids = {b["bookingId"] for b in bookings_repo.list_confirmed_checkins_on(Db(store), "2026-12-20")}
    assert checkin_ids == {"b-conf"}

    # Check-out day queries (review scheduler & 2-day archiver) include `confirmed`, `checked_in`, and `checked_out`
    checkout_ids = {b["bookingId"] for b in bookings_repo.list_confirmed_checkouts_on(Db(store), "2026-12-23")}
    assert checkout_ids == {"b1", "b-conf", "b-in", "b-out"}

    # Checked-out bookings no longer count against MAX_UPCOMING_PER_GUEST cap even before scheduled checkOut date
    cap_store = Store()
    for idx in range(5):
        cap_store.put(
            f"bookings/done-{idx}",
            {**BASE_STAY, "bookingId": f"done-{idx}", "status": "checked_out", "checkOut": "2026-12-25"},
        )
    with patch.object(booking_service, "today", return_value=date(2026, 12, 21)):
        booking_service._enforce_guest_booking_caps(Db(cap_store), "u1", "new-booking")


def test_bb_covers_breakfast_up_to_party_size_and_flags_lunch_dinner_and_excess_breakfast(store):
    # Legacy booking without mealPlan defaults safely to BB; party of 2 adults
    legacy_stay = {k: v for k, v in BASE_STAY.items() if k != "mealPlan"}
    store.docs["bookings/b1"] = {**legacy_stay, "adults": 2, "children": 0}

    bf1 = place(store, at=DAY1_MORNING, message_id="m-bf1", meal="breakfast", dishes=["Full English"], requested_time="8:30 am")
    bf2 = place(store, at=DAY1_MORNING, message_id="m-bf2", meal="breakfast", dishes=["Egg hoppers (2)"], requested_time="8:30 am")
    assert bf1["includedInMealPlan"] is True and bf1["billableLKR"] == 0
    assert bf2["includedInMealPlan"] is True and bf2["billableLKR"] == 0
    assert "Included in your Bed & Breakfast package" in dining_messages.request_text(bf1)
    assert "room 202" not in dining_messages.request_text(bf1)

    # A 3rd breakfast on the same morning for a 2-guest booking exceeds daily party allowance => billable
    bf3 = place(store, at=DAY1_MORNING, message_id="m-bf3", meal="breakfast", dishes=["Butter croissant"], requested_time="9:00 am")
    assert bf3["includedInMealPlan"] is False and bf3["billableLKR"] > 0

    # Dinner on BB is outside package and warns guest via check_dining_order and confirmation message
    with patch.object(dr, "now", return_value=DAY1_EVENING):
        tools = {f.__name__: f for f in make_tools(ToolContext("u1", "c1", "m-chk", db_factory=lambda: Db(store)))}
        checked = tools["check_dining_order"]("dinner", ["Beef steak"], None, "20:00")
    assert checked["includedInMealPlan"] is False and checked["billableLKR"] == 4800
    assert "outside your bed & breakfast booking package" in checked["note"].lower()
    assert "added to their stay bill" in checked["note"].lower()
    assert "includedInMealPlan" in prompts.SYSTEM_PROMPT

    with patch.object(dr, "MAX_OPEN_PER_GUEST", 5):
        dn = place(store, at=DAY1_EVENING, message_id="m-dn", meal="dinner", dishes=["Beef steak"], requested_time="20:00")
    assert dn["includedInMealPlan"] is False and dn["billableLKR"] == 4800
    msg = dining_messages.request_text(dn)
    assert "outside your Bed & Breakfast package" in msg
    assert "LKR 4,800 will be added to your stay bill at check-out" in msg
    assert "room 202" not in msg


def test_hb_multi_guest_allowance_update_recalculation_and_cancel_reconciliation(store):
    # Family of 2 adults + 1 child (party = 3) on Half Board
    store.docs["bookings/b1"] = {**BASE_STAY, "mealPlan": "HB", "adults": 2, "children": 1}

    with patch.object(dr, "MAX_OPEN_PER_GUEST", 6):
        # 2 lunches + 1 dinner on the same day = 3 extra meals (covered by party of 3!)
        l1 = place(store, at=DAY1_NOON, message_id="m-l1", meal="lunch", dishes=["Fish and chips"], requested_time="13:30")
        l2 = place(store, at=DAY1_NOON, message_id="m-l2", meal="lunch", dishes=["Ploughman's platter"], requested_time="13:30")
        d1 = place(store, at=DAY1_NOON, message_id="m-d1", meal="dinner", dishes=["Beef steak"], requested_time="20:00")
        assert l1["includedInMealPlan"] is True and l2["includedInMealPlan"] is True and d1["includedInMealPlan"] is True

        # 4th non-breakfast order on the same day exceeds 3-person HB daily allowance => billable!
        d2 = place(store, at=DAY1_NOON, message_id="m-d2", meal="dinner", dishes=["Beef steak"], requested_time="20:15")
        assert d2["includedInMealPlan"] is False and d2["billableLKR"] == 4800

        # Updating d2's dish recalculates its billableLKR and includes package notice in updated_text
        with patch.object(dr, "now", return_value=DAY1_NOON):
            updated_d2 = dr.update_request(
                Db(store),
                uid="u1",
                reference=d2["reference"],
                dishes=["Lamb chops"],
                requested_time="20:15",
            )
        assert updated_d2["includedInMealPlan"] is False and updated_d2["billableLKR"] == updated_d2["totalLKR"] != 4800
        assert "outside your Half Board package" in dining_messages.updated_text(updated_d2)

        # Cancelling l1 frees 1 HB slot for the day, automatically reconciling d2 to included (billableLKR = 0)!
        with patch.object(dr, "now", return_value=DAY1_NOON):
            dr.cancel_request(Db(store), uid="u1", reference=l1["reference"])

    d2_doc = next(
        doc for path, doc in store.docs.items() if path.startswith("diningRequests/") and doc["reference"] == d2["reference"]
    )
    assert d2_doc["includedInMealPlan"] is True and d2_doc["billableLKR"] == 0


def test_stay_night_cap_and_fb_allowance_and_folio_categories(store):
    # 1-night Half Board stay for 1 adult: at most 1 extra meal across the entire stay
    one_night_hb = {
        **BASE_STAY,
        "mealPlan": "HB",
        "checkIn": "2026-12-20",
        "checkOut": "2026-12-21",
        "nights": 1,
        "adults": 1,
        "children": 0,
        "checkOutTime": "16:00",
    }
    evaluated = meal_plan.evaluate_booking_dining_coverage(
        one_night_hb,
        [
            ("o1", {"meal": "dinner", "requestedFor": datetime(2026, 12, 20, 19, 30, tzinfo=HOTEL_TIMEZONE), "totalLKR": 4800, "status": "served"}),
            ("o2", {"meal": "lunch", "requestedFor": datetime(2026, 12, 21, 13, 0, tzinfo=HOTEL_TIMEZONE), "totalLKR": 3200, "status": "requested"}),
        ],
    )
    assert evaluated["o1"]["includedInMealPlan"] is True and evaluated["o1"]["billableLKR"] == 0
    assert evaluated["o2"]["includedInMealPlan"] is False and evaluated["o2"]["billableLKR"] == 3200

    # Full Board covers breakfast, lunch, and dinner up to party size, and flags duplicate same-meal order
    store.docs["bookings/b1"] = {**BASE_STAY, "mealPlan": "FB", "adults": 1, "children": 0}
    lunch = place(store, at=DAY1_NOON, message_id="m-fb-ln", meal="lunch", dishes=["Fish and chips"], requested_time="13:30")
    dinner = place(store, at=DAY1_NOON, message_id="m-fb-dn", meal="dinner", dishes=["Beef steak"], requested_time="20:00")
    extra_dinner = place(store, at=DAY1_NOON, message_id="m-fb-dn2", meal="dinner", dishes=["Lamb chops"], requested_time="20:30")
    assert lunch["includedInMealPlan"] is True and dinner["includedInMealPlan"] is True
    assert extra_dinner["includedInMealPlan"] is False and extra_dinner["billableLKR"] > 0

    # Folio categories explicitly exclude damages and security rules enforce admin & roomService booking invariants
    assert FolioCategory.values() == ("minibar", "laundry", "extra_service")
    assert UserRole.values() == ("admin", "restaurant", "roomService")
    assert is_staff_claims({"roomService": True}) is True
    assert is_staff_claims({"uid": "guest-1"}) is False
    rules_src = RULES_PATH.read_text(encoding="utf-8")
    assert rules_src.count("{") == rules_src.count("}")
    for fn_name in (
        "isRoomService",
        "validAdultGuestEntry",
        "validCheckInRegistration",
        "validCheckoutSettlement",
        "validBookingCheckIn",
        "validBookingFolioUpdate",
        "validRoomServiceFolioUpdate",
        "validBookingCheckOut",
        "validBookingAdminUpdate",
    ):
        assert f"function {fn_name}(" in rules_src
