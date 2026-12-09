"""One-off: migrates retired room types on existing Firestore `rooms` documents.

Maps:
    "Garden Room"     -> "Standard Room"
    "Sea View Deluxe" -> "Deluxe Room"

Run once when the new room types are deployed, because firestore.rules and admin_save_room
no longer accept the retired room type names.
    functions/venv/bin/python scripts/migrate_room_types.py          (dry run)
    functions/venv/bin/python scripts/migrate_room_types.py --apply
"""

import sys

import firebase_admin
from firebase_admin import firestore

RENAMES = {
    "Garden Room": "Standard Room",
    "Sea View Deluxe": "Deluxe Room",
}

firebase_admin.initialize_app(options={"projectId": "thambili-bay-concierge"})
db = firestore.client()
for d in db.collection("rooms").stream():
    current = d.to_dict().get("type")
    updated = RENAMES.get(current)
    if not updated:
        continue
    print(("renaming" if "--apply" in sys.argv else "would rename"), d.id, d.get("number"), f"{current!r} -> {updated!r}")
    if "--apply" in sys.argv:
        d.reference.update({"type": updated})
