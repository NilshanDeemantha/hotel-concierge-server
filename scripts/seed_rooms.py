"""Seeds one room entity per RoomType (numbered 001, 101, 201, ..., 801) in Firestore `rooms`
with 5 Firebase Storage photos each, and archives any retired legacy demo rooms safely.

Usage:
    functions/venv/bin/python scripts/seed_rooms.py              # dry run
    functions/venv/bin/python scripts/seed_rooms.py --apply      # upload photos & write Firestore
"""

import argparse
import sys
import urllib.parse
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "functions"))

from admin.room_validation import calculate_discounted_price, validate_room  # noqa: E402
from core.config import DEFAULT_CHECK_IN_TIME, DEFAULT_CHECK_OUT_TIME, ROOM_PHOTO_URL_PREFIX, STORAGE_BUCKET  # noqa: E402
from core.enums import (  # noqa: E402
    Collection,
    RoomType,
    default_amenities_for,
    default_board_supplements_for,
    default_discount_for,
    default_max_guests_for,
)

PROJECT = "thambili-bay-concierge"
WEB_IMAGES = ROOT.parent / "hotel-concierge-web" / "public" / "images"

# One entity per room type, each starting at a 100-multiple (001, 101, 201, ..., 801).
SEED_ROOMS: list[dict] = [
    {
        "id": "room001",
        "number": "001",
        "name": "Room 001",
        "type": RoomType.STANDARD_ROOM,
        "price": 22000,
        "notice": "",
        "photo_files": [
            "room-standard.jpg",
            "room-garden.jpg",
            "room-detail-bath.jpg",
            "exp-pool.jpg",
            "hotel-front.jpg",
        ],
    },
    {
        "id": "room101",
        "number": "101",
        "name": "Room 101",
        "type": RoomType.DELUXE_ROOM,
        "price": 34000,
        "notice": "",
        "photo_files": [
            "room-deluxe.jpg",
            "room-detail-balcony.jpg",
            "room-detail-bath.jpg",
            "room-seaview.jpg",
            "hero-beach.jpg",
        ],
    },
    {
        "id": "room201",
        "number": "201",
        "name": "Room 201",
        "type": RoomType.DELUXE_SUITE,
        "price": 46000,
        "notice": "",
        "photo_files": [
            "room-deluxe-suite.jpg",
            "room-detail-lounge.jpg",
            "room-detail-balcony.jpg",
            "room-detail-bath.jpg",
            "room-seaview.jpg",
        ],
    },
    {
        "id": "room301",
        "number": "301",
        "name": "Room 301",
        "type": RoomType.PREMIUM_ROOM,
        "price": 54000,
        "notice": "",
        "photo_files": [
            "room-premium.jpg",
            "room-detail-bath.jpg",
            "room-detail-balcony.jpg",
            "room-seaview.jpg",
            "hero-beach.jpg",
        ],
    },
    {
        "id": "room401",
        "number": "401",
        "name": "Room 401",
        "type": RoomType.PREMIUM_SUITE,
        "price": 68000,
        "notice": "",
        "photo_files": [
            "room-premium-suite.jpg",
            "room-detail-lounge.jpg",
            "room-detail-balcony.jpg",
            "room-detail-bath.jpg",
            "exp-dining.jpg",
        ],
    },
    {
        "id": "room501",
        "number": "501",
        "name": "Room 501",
        "type": RoomType.LUXURY_ROOM,
        "price": 82000,
        "notice": "",
        "photo_files": [
            "room-luxury.jpg",
            "room-detail-balcony.jpg",
            "room-detail-bath.jpg",
            "hero-beach.jpg",
            "hotel-front.jpg",
        ],
    },
    {
        "id": "room601",
        "number": "601",
        "name": "Room 601",
        "type": RoomType.LUXURY_SUITE,
        "price": 105000,
        "notice": "",
        "photo_files": [
            "room-luxury-suite.jpg",
            "room-detail-courtyard.jpg",
            "room-detail-lounge.jpg",
            "room-detail-bath.jpg",
            "room-detail-balcony.jpg",
        ],
    },
    {
        "id": "room701",
        "number": "701",
        "name": "Room 701",
        "type": RoomType.FAMILY_SUITE,
        "price": 78000,
        "notice": "",
        "photo_files": [
            "room-family-suite.jpg",
            "room-detail-lounge.jpg",
            "room-detail-balcony.jpg",
            "room-detail-bath.jpg",
            "exp-pool.jpg",
        ],
    },
    {
        "id": "room801",
        "number": "801",
        "name": "Room 801",
        "type": RoomType.VILLA,
        "price": 145000,
        "notice": "",
        "photo_files": [
            "room-villa.jpg",
            "room-detail-courtyard.jpg",
            "room-detail-lounge.jpg",
            "room-detail-bath.jpg",
            "exp-pool.jpg",
        ],
    },
]

RETIRED_TYPE_FALLBACK = {
    "Garden Room": RoomType.STANDARD_ROOM.value,
    "Sea View Deluxe": RoomType.DELUXE_ROOM.value,
}


def storage_download_url(room_id: str, filename: str, token: str) -> str:
    encoded = urllib.parse.quote(f"rooms/{room_id}/{filename}", safe="")
    return f"https://firebasestorage.googleapis.com/v0/b/{STORAGE_BUCKET}/o/{encoded}?alt=media&token={token}"


def upload_room_photos(bucket, room_id: str, photo_files: list[str]) -> list[str]:
    urls: list[str] = []
    for index, filename in enumerate(photo_files, start=1):
        local_path = WEB_IMAGES / filename
        if not local_path.is_file():
            raise FileNotFoundError(f"Missing source photo: {local_path}")
        dest_name = f"photo-{index}.jpg"
        blob_path = f"rooms/{room_id}/{dest_name}"
        blob = bucket.blob(blob_path)
        token = str(uuid.uuid4())
        blob.metadata = {"firebaseStorageDownloadTokens": token}
        blob.cache_control = "public, max-age=31536000"
        blob.upload_from_filename(str(local_path), content_type="image/jpeg")
        urls.append(storage_download_url(room_id, dest_name, token))
    return urls


def build_room_payload(spec: dict, photos: list[str]) -> dict:
    discount_percent = spec.get("discountPercent", default_discount_for(spec["type"]))
    default_hb, default_fb = default_board_supplements_for(spec["type"])
    hb_meal = spec.get("halfBoardMealPrice", default_hb)
    fb_meal = spec.get("fullBoardMealPrice", default_fb)
    max_guests = spec.get("maxGuests", default_max_guests_for(spec["type"]))
    payload = validate_room(
        {
            "id": spec["id"],
            "number": spec["number"],
            "name": spec["name"],
            "type": spec["type"].value,
            "amenities": default_amenities_for(spec["type"]),
            "price": spec["price"],
            "discountPercent": discount_percent,
            "halfBoardMealPrice": hb_meal,
            "fullBoardMealPrice": fb_meal,
            "maxGuests": max_guests,
            "notice": spec["notice"],
            "photos": photos,
            "active": True,
        }
    )
    payload["checkIn"] = DEFAULT_CHECK_IN_TIME
    payload["checkOut"] = DEFAULT_CHECK_OUT_TIME
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed one room entity per RoomType (001..801) with Storage photos.")
    parser.add_argument("--apply", action="store_true", help="Upload photos to Firebase Storage and write Firestore.")
    parser.add_argument(
        "--pricing-only",
        action="store_true",
        help="Update only price, discountPercent, and discountedPrice on existing seeded rooms (no photo re-upload).",
    )
    args = parser.parse_args()

    seeded_ids = {spec["id"] for spec in SEED_ROOMS}
    seeded_numbers = {spec["number"] for spec in SEED_ROOMS}

    # Validate every spec and verify source images exist before touching cloud resources.
    for spec in SEED_ROOMS:
        mock_photos = [f"{ROOM_PHOTO_URL_PREFIX}{spec['id']}%2Fphoto-{i}.jpg?alt=media&token=dry" for i in range(1, 6)]
        for filename in spec["photo_files"]:
            if not (WEB_IMAGES / filename).is_file():
                raise FileNotFoundError(f"Missing photo file: {WEB_IMAGES / filename}")
        validated = build_room_payload(spec, mock_photos)
        mode = "pricing-only" if args.pricing_only else ("apply" if args.apply else "dry-run")
        print(
            f"[{mode}] {validated['id']} | #{validated['number']} | {validated['type']:13s} | "
            f"max {validated['maxGuests']} | BB LKR {validated['price']:>7,} (-{validated['discountPercent']}%) -> {validated['discountedPrice']:>7,} | "
            f"HB {validated['halfBoardPrice']:>7,} (+{validated['halfBoardMealPrice']:,}) | "
            f"FB {validated['fullBoardPrice']:>7,} (+{validated['fullBoardMealPrice']:,})"
        )

    if not args.apply and not args.pricing_only:
        print("\nDry run complete. Re-run with --apply (full seed) or --pricing-only (update pricing in Firestore).")
        return 0

    import firebase_admin
    from firebase_admin import firestore, storage

    firebase_admin.initialize_app(options={"projectId": PROJECT, "storageBucket": STORAGE_BUCKET})
    db = firestore.client()

    if args.pricing_only:
        for spec in SEED_ROOMS:
            room_id = spec["id"]
            price = spec["price"]
            discount_percent = spec.get("discountPercent", default_discount_for(spec["type"]))
            discounted_price = calculate_discounted_price(price, discount_percent)
            default_hb, default_fb = default_board_supplements_for(spec["type"])
            hb_meal = spec.get("halfBoardMealPrice", default_hb)
            fb_meal = spec.get("fullBoardMealPrice", default_fb)
            hb_total = discounted_price + hb_meal
            fb_total = discounted_price + fb_meal
            max_guests = spec.get("maxGuests", default_max_guests_for(spec["type"]))
            ref = db.collection(Collection.ROOMS).document(room_id)
            if not ref.get().exists:
                raise RuntimeError(f"Room {room_id} does not exist in Firestore; run --apply first.")
            ref.update(
                {
                    "price": price,
                    "discountPercent": discount_percent,
                    "discountedPrice": discounted_price,
                    "halfBoardMealPrice": hb_meal,
                    "fullBoardMealPrice": fb_meal,
                    "halfBoardPrice": hb_total,
                    "fullBoardPrice": fb_total,
                    "maxGuests": max_guests,
                    "updatedAt": firestore.SERVER_TIMESTAMP,
                }
            )
            print(
                f"updated {room_id}: Room {spec['number']} ({spec['type'].value}, max {max_guests}) "
                f"BB LKR {discounted_price:,} (-{discount_percent}%) | HB LKR {hb_total:,} | FB LKR {fb_total:,}"
            )
        print(f"\nDone: updated discount & board pricing on {len(SEED_ROOMS)} active rooms (001..801).")
        return 0

    bucket = storage.bucket()

    # Archive any legacy non-seeded room documents cleanly (preserving IDs for historical bookings).
    archived = 0
    for snap in db.collection(Collection.ROOMS).stream():
        if snap.id in seeded_ids:
            continue
        data = snap.to_dict() or {}
        number = str(data.get("number", ""))
        updates: dict = {"active": False, "updatedAt": firestore.SERVER_TIMESTAMP}
        if number in seeded_numbers or not number.startswith("OLD-"):
            archived += 1
            updates["number"] = f"OLD-{archived:03d}"
        if data.get("type") in RETIRED_TYPE_FALLBACK:
            updates["type"] = RETIRED_TYPE_FALLBACK[data["type"]]
        if data.get("active") or "number" in updates or "type" in updates:
            print(f"Archiving legacy room {snap.id} (was #{number} {data.get('type')}) -> {updates.get('number', number)} inactive")
            snap.reference.update(updates)

    # Upload 5 photos per room and write the validated room document.
    for spec in SEED_ROOMS:
        room_id = spec["id"]
        urls = upload_room_photos(bucket, room_id, spec["photo_files"])
        payload = build_room_payload(spec, urls)
        doc_fields = {k: v for k, v in payload.items() if k != "id"}
        ref = db.collection(Collection.ROOMS).document(room_id)
        if ref.get().exists:
            ref.set({**doc_fields, "updatedAt": firestore.SERVER_TIMESTAMP}, merge=True)
            action = "updated"
        else:
            ref.set({**doc_fields, "createdAt": firestore.SERVER_TIMESTAMP, "updatedAt": firestore.SERVER_TIMESTAMP})
            action = "created"
        print(f"{action} {room_id}: Room {payload['number']} ({payload['type']}) with {len(urls)} Storage photos")

    print(f"\nDone: seeded {len(SEED_ROOMS)} active rooms (001..801) with Firebase Storage photos.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
