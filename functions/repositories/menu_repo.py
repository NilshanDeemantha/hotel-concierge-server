"""Firestore queries for the `menuItems` collection."""

from core.config import MAX_MENU_QUERY
from core.enums import Collection


def list_menu_items(db) -> list[tuple[str, dict]]:
    """Fetches all menu item `(id, data)` pairs capped at MAX_MENU_QUERY."""
    return [
        (snap.id, snap.to_dict() or {})
        for snap in db.collection(Collection.MENU_ITEMS).limit(MAX_MENU_QUERY).stream()
    ]


def list_available_dishes_for_meal(db, meal: str) -> list[dict]:
    """Returns available dishes for `meal` ordered by `sortOrder`."""
    items = [data for _, data in list_menu_items(db) if data.get("meal") == meal and data.get("available") is True]
    return sorted(items, key=lambda item: item.get("sortOrder", 0))
