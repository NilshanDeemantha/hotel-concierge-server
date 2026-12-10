import json
import sys
from pathlib import Path

import pytest

from core.errors import DiningError
from dining import validation as dining
from dining.validation import validate_order
from fakes import Db, Store

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import seed_menu  # noqa: E402

ITEMS = json.loads((Path(seed_menu.__file__).with_name("menu_items.json")).read_text())


@pytest.fixture
def db():
    store = Store()
    for item in ITEMS:
        store.put(f"menuItems/{seed_menu.doc_id(item)}", {**item, "available": True})
    return Db(store)


def refused(db, meal, dishes, special_requests=None) -> str:
    with pytest.raises(DiningError) as e:
        validate_order(db, meal, dishes, special_requests)
    return e.value.message


def test_one_dish_of_each_course_is_accepted_and_totalled_in_meal_order(db):
    order = validate_order(db, "Dinner", ["Soft drinks", "Beef steak", "Crab cakes", "Cheesecake"])
    assert order["meal"] == "dinner"
    assert [i["course"] for i in order["items"]] == ["starter", "main", "dessert", "drink"]
    assert order["totalLKR"] == 2900 + 4800 + 1400 + 500 and order["items"][0]["id"] == "dinner-crab-cakes"


def test_a_shorter_order_and_the_dish_id_work(db):
    assert validate_order(db, "lunch", ["Fish and chips"])["totalLKR"] == 3200
    assert validate_order(db, "lunch", ["lunch-fish-and-chips", "  FISH AND CHIPS "])["items"][0]["name"] == "Fish and chips"


@pytest.mark.parametrize("dishes, words", [
    (["Crab cakes", "Prawn cocktail"], "one starter"),
    (["Beef steak", "Lamb chops"], "one main course"),
    (["Jaffna crab curry", "Lamb chops"], "one main course"),
    (["Cheesecake", "Crème brûlée"], "one dessert"),
    (["Soft drinks", "Fresh juice"], "one drink"),
    (["Chips or mashed potato", "Garden salad"], "one side"),
])
def test_two_dishes_of_the_same_course_are_refused_naming_both(db, dishes, words):
    message = refused(db, "dinner", dishes)
    assert words in message and all(d in message for d in dishes) and "check one order per person" in message


def test_a_dish_of_another_meal_is_refused_and_says_where_it_is(db):
    message = refused(db, "dinner", ["Beef steak", "Fish cutlets (4)"])
    assert "Fish cutlets (4) is on the lunch menu, not the dinner menu" in message and "one meal only" in message
    assert "breakfast menu, not the lunch" in refused(db, "lunch", ["Full English"])
    late = refused(db, "lunch", ["Mushroom risotto"])
    assert "dinner is served 6:30 pm to 10:00 pm" in late and "check it as a dinner order" in late


def test_a_dish_name_with_the_meal_added_still_matches_and_the_real_name_is_used(db):
    assert validate_order(db, "breakfast", ["Full English Breakfast"])["items"][0]["name"] == "Full English"
    assert "breakfast menu, not the lunch" in refused(db, "lunch", ["full english breakfast"])
    assert "could not find" in refused(db, "breakfast", ["Breakfast"])


def test_a_dish_that_is_on_two_menus_is_read_from_the_meal_asked(db):
    assert validate_order(db, "breakfast", ["Fresh juice"])["items"][0]["id"] == "breakfast-fresh-juice"
    assert validate_order(db, "dinner", ["Fresh juice"])["items"][0]["id"] == "dinner-fresh-juice"


def test_unknown_dishes_unavailable_dishes_and_empty_orders_are_refused(db):
    assert "could not find" in refused(db, "dinner", ["Beef Wellington"])
    assert "Tell me which dishes" in refused(db, "dinner", [])
    assert "Tell me which dishes" in refused(db, "dinner", ["", "  "])
    db.store.docs["menuItems/dinner-beef-steak"]["available"] = False
    assert "Beef steak is not available" in refused(db, "dinner", ["Beef steak"])
    db.store.docs["menuItems/dinner-cheesecake"].pop("available")
    assert "not available" in refused(db, "dinner", ["Cheesecake"])


def test_the_meal_must_be_breakfast_lunch_or_dinner(db):
    for meal in ("", "brunch", None):
        assert "which meal" in refused(db, meal, ["Beef steak"])


def test_a_request_cannot_name_more_dishes_than_there_are_courses_and_one_per_course_holds(db):
    five = ["Crab cakes", "Beef steak", "Chips or mashed potato", "Cheesecake", "Soft drinks"]
    assert len(validate_order(db, "dinner", five)["items"]) == len(dining.COURSES)
    assert "one main course" in refused(db, "dinner", five + ["Roast chicken"])


@pytest.mark.parametrize("said, real", [
    ("CRAB CAKES", "Crab cakes"), ("crab cake", "Crab cakes"), ("Crab cakess", "Crab cakes"), ("crabcakes", "Crab cakes"),
    ("beef stake", "Beef steak"), ("soft drink", "Soft drinks"), ("Creme brulee", "Crème brûlée"), ("  cheese   cake ", "Cheesecake"),
    ("Chiken in coconut gravy", "Chicken in coconut gravy"), ("jaffna crab cury", "Jaffna crab curry"),
])
def test_typos_capital_letters_accents_and_plurals_are_forgiven_and_the_real_name_is_used(db, said, real):
    assert validate_order(db, "dinner", [said])["items"][0]["name"] == real


def test_the_same_forgiveness_applies_to_dishes_of_other_menus_and_punctuation(db):
    assert validate_order(db, "lunch", ["ploughmans platter"])["items"][0]["name"] == "Ploughman's platter"
    assert validate_order(db, "breakfast", ["egg hopper"])["items"][0]["name"] == "Egg hoppers (2)"
    assert "lunch menu, not the dinner menu" in refused(db, "dinner", ["fish cutlet"])


def test_a_guess_is_never_made_between_two_close_dishes_or_for_something_else(db):
    assert "not sure" in refused(db, "dinner", ["Crab"]) or "could not find" in refused(db, "dinner", ["Crab"])
    for far in ("Beef Wellington", "pizza", "steak house special", "x"):
        assert "could not find" in refused(db, "dinner", [far])
    two = validate_order(db, "dinner", ["Beef steak", "Soft drink"])
    assert [i["name"] for i in two["items"]] == ["Beef steak", "Soft drinks"]
    assert "only one starter" in refused(db, "dinner", ["crab cake", "prawn coctail"])


def test_a_dish_is_forgiven_only_within_the_meal_asked_when_both_menus_have_it(db):
    assert validate_order(db, "dinner", ["fresh juise"])["items"][0]["id"] == "dinner-fresh-juice"
    assert validate_order(db, "breakfast", ["fresh juise"])["items"][0]["id"] == "breakfast-fresh-juice"


def test_a_special_request_stays_with_its_dish_whatever_order_the_dishes_are_sorted_into(db):
    order = validate_order(db, "dinner", ["Cheesecake", "Beef steak", "Crab cakes"], ["low sugar", "", "less spicy please"])
    notes = {i["name"]: i["specialRequest"] for i in order["items"]}
    assert notes == {"Crab cakes": "less spicy please", "Beef steak": "", "Cheesecake": "low sugar"}
    assert [i["course"] for i in order["items"]] == ["starter", "main", "dessert"]


def test_no_special_requests_gives_empty_ones_and_the_note_for_a_repeated_dish_is_kept(db):
    assert validate_order(db, "dinner", ["Beef steak"])["items"][0]["specialRequest"] == ""
    twice = validate_order(db, "dinner", ["Beef steak", "beef stake"], ["", "no pepper"])
    assert len(twice["items"]) == 1 and twice["items"][0]["specialRequest"] == "no pepper"


def test_a_special_request_is_one_clean_line_of_limited_length(db):
    item = validate_order(db, "dinner", ["Beef steak"], ["  well\ndone \t and\x00 no   onion  " + "x" * 300])["items"][0]
    assert item["specialRequest"].startswith("well done and no onion x") and "\n" not in item["specialRequest"] and "\x00" not in item["specialRequest"]
    assert len(item["specialRequest"]) == dining.MAX_NOTE_CHARS
    assert validate_order(db, "dinner", ["Beef steak"], [None])["items"][0]["specialRequest"] == ""


def test_special_requests_must_line_up_with_the_dishes(db):
    assert "one special request for each dish" in refused(db, "dinner", ["Crab cakes", "Beef steak"], ["less spicy"])
    assert "one special request for each dish" in refused(db, "dinner", ["Crab cakes"], ["a", "b"])
