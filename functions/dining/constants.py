"""Constants, limits, menu metadata, and enum-derived lookup tables for the dining domain."""

from core.config import MENU_FILE_URL_PREFIX
from core.enums import Course, DiningRequestStatus, DiningService, Meal

URL_PREFIX = MENU_FILE_URL_PREFIX
MENU_PDF = {
    "url": URL_PREFIX + "thambili-bay-a-la-carte-menu.pdf?alt=media&token=dcb27fe5-3256-40e3-994c-7332d97b83ba",
    "name": "Thambili Bay - A la carte menu.pdf",
}

MEALS = Meal.values()
MEAL_HOURS = {
    Meal.BREAKFAST: {"served": "7:00 am to 10:30 am", "prep": "20 to 30 minutes"},
    Meal.LUNCH: {"served": "12:00 pm to 3:30 pm", "prep": "30 to 40 minutes"},
    Meal.DINNER: {"served": "6:30 pm to 10:00 pm", "prep": "35 to 45 minutes"},
}
MEAL_SERVING_WINDOWS = {
    Meal.BREAKFAST: ("07:00", "10:30"),
    Meal.LUNCH: ("12:00", "15:30"),
    Meal.DINNER: ("18:30", "22:00"),
}

# Waiting window (minutes) before kitchen prep begins during which guests may still change or cancel dishes.
CHANGE_WINDOW_BUFFER_MINUTES = 5

DEFAULT_PREP_MINUTES_BY_COURSE = {
    Course.DRINK: 5,
    Course.DESSERT: 10,
    Course.SIDE: 15,
    Course.STARTER: 15,
    Course.MAIN: 30,
}
DEFAULT_PREP_MINUTES_BY_MEAL = {
    Meal.BREAKFAST: 20,
    Meal.LUNCH: 30,
    Meal.DINNER: 35,
}

ACTIVE_DINING_STATUSES = (DiningRequestStatus.REQUESTED, DiningRequestStatus.PREPARING)

COURSES = {
    Course.STARTER: "starter",
    Course.MAIN: "main course",
    Course.SIDE: "side",
    Course.DESSERT: "dessert",
    Course.DRINK: "drink",
}

SERVICES = {
    DiningService.ROOM: "brought to your room",
    DiningService.RESTAURANT: "served at the restaurant",
}

MAX_ITEMS = 40
MAX_NOTE_CHARS = 120
FUZZY_MIN_RATIO = 0.8
FUZZY_MIN_GAP = 0.05

MAX_OPEN_PER_GUEST = 3
NO_ACTIVE_STAY_ERROR = (
    "Dining requests are for guests during their stay, and I could not find a confirmed booking on your "
    "account that covers right now."
)
