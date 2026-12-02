"""One-off: renames the facility "Extra bed on request" to "Extra bed on request (paid)" on every room.

Run once when the bed types are deployed, because the rules and the admin_save_room validator no longer accept the old name.
    functions/venv/bin/python scripts/migrate_extra_bed.py          (dry run)
    functions/venv/bin/python scripts/migrate_extra_bed.py --apply
"""

import sys

import firebase_admin
from firebase_admin import firestore

OLD, NEW = "Extra bed on request", "Extra bed on request (paid)"

firebase_admin.initialize_app(options={"projectId": "thambili-bay-concierge"})
db = firestore.client()
for d in db.collection("rooms").stream():
    amenities = d.to_dict().get("amenities", [])
    if OLD not in amenities:
        continue
    fixed = [NEW if a == OLD else a for a in amenities]
    print(("renaming" if "--apply" in sys.argv else "would rename"), d.id, d.get("number"))
    if "--apply" in sys.argv:
        d.reference.update({"amenities": fixed})
