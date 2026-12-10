from unittest.mock import MagicMock, patch

import pytest

from admin import room_validation, rooms
from core.config import ROOM_PHOTO_URL_PREFIX
from core.errors import AdminError


def doc(id, **data):
    d = MagicMock(id=id)
    d.to_dict.return_value = data
    d.exists = True
    return d


@pytest.fixture
def coll():
    with patch("admin.rooms.firestore.client") as client:
        c = client.return_value.collection.return_value
        c.where.return_value.stream.return_value = []
        yield c


def photos(room_id="r1", n=5):
    return [f"{ROOM_PHOTO_URL_PREFIX}{room_id}%2F{i}.jpg?alt=media&token=t" for i in range(n)]


ROOM = {"id": "r1", "number": "101", "name": "Palm Room", "type": "Standard Room", "price": 15000, "photos": photos()}
SAVED = {
    **ROOM,
    "amenities": [],
    "discountPercent": 0,
    "discountedPrice": 15000,
    "halfBoardMealPrice": 0,
    "fullBoardMealPrice": 0,
    "halfBoardPrice": 15000,
    "fullBoardPrice": 15000,
    "maxGuests": 2,
    "notice": "",
    "active": True,
}


def test_validate_room():
    assert room_validation.validate_room(ROOM) == SAVED
    full = room_validation.validate_room({
        **ROOM,
        "number": "A-1",
        "amenities": ["Ceiling fan", "Wardrobe"],
        "notice": " No smoking ",
        "active": False,
    })
    assert (full["amenities"], full["notice"], full["active"]) == (["Ceiling fan", "Wardrobe"], "No smoking", False)
    assert len(room_validation.validate_room({**ROOM, "photos": photos(n=10)})["photos"]) == 10
    bad_cases = [
        {"id": None}, {"id": ""}, {"id": "a/b"}, {"id": "x" * 41},
        {"number": ""}, {"number": "x" * 11}, {"number": "1 2"}, {"number": 5},
        {"type": "Nope"}, {"type": "Garden Room"}, {"type": "Sea View Deluxe"}, {"active": "yes"}, {"name": " "}, {"name": "x" * 61}, {"name": 5},
        {"amenities": ["Jacuzzi"]}, {"amenities": ["Wardrobe", "Wardrobe"]}, {"amenities": "Wardrobe"},
        {"amenities": ["Non-smoking", "Smoking allowed"]},
        {"price": 0}, {"price": -5}, {"price": 99.5}, {"price": "100"}, {"price": True},
        {"price": room_validation.MAX_PRICE_LKR + 1},
        {"discountPercent": -10}, {"discountPercent": 5}, {"discountPercent": 9},
        {"discountPercent": 51}, {"discountPercent": 100}, {"discountPercent": 15.5},
        {"discountPercent": "20"}, {"discountPercent": True},
        {"halfBoardMealPrice": -1}, {"halfBoardMealPrice": 500.5}, {"halfBoardMealPrice": "500"}, {"halfBoardMealPrice": True},
        {"halfBoardMealPrice": room_validation.MAX_PRICE_LKR + 1},
        {"fullBoardMealPrice": -1}, {"fullBoardMealPrice": 1000.5}, {"fullBoardMealPrice": "1000"}, {"fullBoardMealPrice": True},
        {"halfBoardMealPrice": 6000, "fullBoardMealPrice": 5000},
        {"maxGuests": 0}, {"maxGuests": -1}, {"maxGuests": 13}, {"maxGuests": 2.5}, {"maxGuests": "2"}, {"maxGuests": True},
        {"photos": photos(n=4)}, {"photos": photos(n=11)}, {"photos": photos() * 2}, {"photos": None},
        {"photos": [*photos(n=4), "https://evil.example/x.jpg"]}, {"photos": [*photos(n=4), 5]},
        {"photos": photos("other")},
        {"notice": 5}, {"notice": "x" * 301},
    ]
    for bad in bad_cases:
        with pytest.raises(AdminError) as e:
            room_validation.validate_room({**ROOM, **bad})
        assert e.value.status == 400, bad


def test_save_room_creates_with_the_given_id(coll):
    coll.document.return_value.get.return_value = MagicMock(exists=False)
    out = rooms.save_room(ROOM)
    coll.document.assert_called_with("r1")
    assert out == {"room": SAVED}
    saved = coll.document.return_value.set.call_args[0][0]
    assert saved["number"] == "101" and "createdAt" in saved and "updatedAt" in saved


def test_save_room_updates_an_existing_room(coll):
    coll.document.return_value.get.return_value = doc("r1")
    rooms.save_room(ROOM)
    saved = coll.document.return_value.set.call_args[0][0]
    assert "createdAt" not in saved and "updatedAt" in saved


def test_save_room_duplicate_number_conflicts(coll):
    coll.where.return_value.stream.return_value = [doc("other")]
    with pytest.raises(AdminError) as e:
        rooms.save_room(ROOM)
    assert (e.value.status, e.value.message) == (409, "Room number already in use.")
    coll.where.return_value.stream.return_value = [doc("r1")]
    coll.document.return_value.get.return_value = doc("r1")
    assert rooms.save_room(ROOM)["room"]["id"] == "r1"


def test_bed_types_and_the_paid_extra_bed_are_facilities():
    beds = ["King bed", "Queen bed", "2 single beds", "1 single bed", "Extra bed on request (paid)"]
    assert room_validation.validate_room({**ROOM, "amenities": beds})["amenities"] == beds
    with pytest.raises(AdminError):
        room_validation.validate_room({**ROOM, "amenities": ["Extra bed on request"]})


def test_all_supported_room_types_validate():
    from core.enums import RoomType, default_amenities_for, default_board_supplements_for, default_discount_for, default_max_guests_for

    for room_type in RoomType:
        defaults = default_amenities_for(room_type)
        discount = default_discount_for(room_type)
        hb_meal, fb_meal = default_board_supplements_for(room_type)
        max_guests = default_max_guests_for(room_type)
        assert 10 <= discount <= 50
        assert 0 < hb_meal < fb_meal
        assert 2 <= max_guests <= 6
        saved = room_validation.validate_room(
            {
                **ROOM,
                "type": room_type.value,
                "amenities": defaults,
                "discountPercent": discount,
                "halfBoardMealPrice": hb_meal,
                "fullBoardMealPrice": fb_meal,
                "maxGuests": max_guests,
            }
        )
        expected_bb = room_validation.calculate_discounted_price(ROOM["price"], discount)
        assert saved["type"] == room_type.value and saved["amenities"] == defaults
        assert saved["discountPercent"] == discount
        assert saved["discountedPrice"] == expected_bb
        assert saved["halfBoardPrice"] == expected_bb + hb_meal
        assert saved["fullBoardPrice"] == expected_bb + fb_meal
        assert saved["maxGuests"] == max_guests


def test_discount_rounding_to_nearest_rupee():
    assert room_validation.calculate_discounted_price(22000, 10) == 19800
    assert room_validation.calculate_discounted_price(34000, 15) == 28900
    assert room_validation.calculate_discounted_price(25005, 10) == 22505  # exact .5 rounds half-up
    assert room_validation.calculate_discounted_price(25004, 10) == 22504  # .6 rounds up
    assert room_validation.calculate_discounted_price(25001, 10) == 22501  # .9 rounds up
    assert room_validation.calculate_discounted_price(25003, 10) == 22503  # .7 rounds up
    assert room_validation.calculate_discounted_price(25001, 13) == 21751  # 21750.87 -> 21751
    assert room_validation.calculate_discounted_price(25001, 33) == 16751  # 16750.67 -> 16751
    assert room_validation.calculate_discounted_price(25001, 0) == 25001
    saved = room_validation.validate_room({**ROOM, "price": 25005, "discountPercent": 10})
    assert saved["discountPercent"] == 10 and saved["discountedPrice"] == 22505
