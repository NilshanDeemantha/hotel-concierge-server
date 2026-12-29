"""Assigns rooms to staff, and checks and saves cleaning records: the proof of how a room was left for a guest."""

from firebase_admin import auth, firestore, storage
from google.api_core.exceptions import AlreadyExists

from admin.constants import ROOM_ID_RE
from cleaning.constants import MAX_VIDEO_BYTES, MAX_VIDEO_SECONDS, MIN_VIDEO_SECONDS, VIDEO_ID_RE
from core.config import STORAGE_BUCKET
from core.enums import BookingStatus, CleaningTask, Collection, Permission, UserRole
from core.errors import AdminError
from repositories import bookings_repo, rooms_repo


def _matches(pattern, value: object) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _name(claims: dict) -> str:
    return claims.get("name") or claims.get("email") or ""


def _check_video(path: str) -> None:
    """Checks the file staff uploaded straight to Storage. It proves type and size, never the real length."""
    blob = storage.bucket(STORAGE_BUCKET).get_blob(path)
    if blob is None or not (blob.content_type or "").startswith("video/") or not 0 < (blob.size or 0) <= MAX_VIDEO_BYTES:
        raise AdminError(400, "The video did not upload correctly. Please upload it again.")


def _active_room(db, room_id: object) -> dict:
    if not _matches(ROOM_ID_RE, room_id):
        raise AdminError(400, "Pick a room first.")
    room = rooms_repo.get_room(db, room_id)
    if not room or room.get("active") is not True:
        raise AdminError(404, "This room could not be found.")
    return room


def assign_cleaning(db, body: dict, claims: dict) -> dict:
    """Gives a room's next cleaning to one room service staff member, or to nobody when `uid` is null."""
    room_id, uid = body.get("roomId"), body.get("uid", "")
    _active_room(db, room_id)
    ref = db.collection(Collection.CLEANING_ASSIGNMENTS).document(room_id)
    if uid is None:
        ref.delete()
    else:
        ref.set({
            "uid": uid,
            "name": _room_service_name(uid),
            "assignedBy": claims["uid"],
            "assignedAt": firestore.SERVER_TIMESTAMP,
        })
    return {"roomId": room_id, "uid": uid}


def _room_service_name(uid: object) -> str:
    """Name of a room service staff member; refuses anyone who could not open the staff page."""
    try:
        user = auth.get_user(uid) if isinstance(uid, str) and 0 < len(uid) <= 128 else None
    except auth.UserNotFoundError:
        user = None
    claims = (user and user.custom_claims) or {}
    allowed = claims.get(UserRole.ROOM_SERVICE) is True or Permission.ROOM_SERVICE_CHARGES in claims.get("permissions", [])
    if not user or user.disabled or not allowed:
        raise AdminError(400, "Pick someone from the room service staff.")
    return user.display_name or user.email or ""


def _prepared_for(db, booking_id: object, room_id: str, ticked: object) -> dict:
    """Who the room was cleaned for and what they asked for, after checking that every request was ticked."""
    if booking_id is None:
        return {"bookingReference": "", "guestName": "", "requests": []}
    if not _matches(ROOM_ID_RE, booking_id) or not isinstance(ticked, list):
        raise AdminError(400, "Invalid booking or guest requests.")
    booking = bookings_repo.get_booking(db, booking_id) or {}
    requests = booking.get("roomRequests") or []
    if (
        booking.get("roomId") != room_id
        or booking.get("status") not in (BookingStatus.CONFIRMED, BookingStatus.CHECKED_IN)
        or any(item not in ticked for item in requests)
    ):
        raise AdminError(409, "The guest's requests for this room have changed. Check the list and send again.")
    return {"bookingReference": booking.get("reference", ""), "guestName": booking.get("guestName", ""), "requests": requests}


def submit_cleaning(db, body: dict, claims: dict) -> dict:
    """Saves `roomCleanings/{videoId}` and ends the room's assignment. One video makes one record, which nobody can change."""
    room_id, video_id = body.get("roomId"), body.get("videoId")
    checklist, seconds = body.get("checklist"), body.get("durationSeconds")
    if not _matches(VIDEO_ID_RE, video_id):
        raise AdminError(400, "Record and upload a video of the room first.")
    if not isinstance(checklist, list) or sorted(map(str, checklist)) != sorted(CleaningTask):
        raise AdminError(400, "Tick every item on the checklist first.")
    # The length is what the page measured while recording: the server cannot prove it without decoding the video.
    if type(seconds) is not int or not MIN_VIDEO_SECONDS <= seconds <= MAX_VIDEO_SECONDS:
        raise AdminError(400, "The video must be between 30 seconds and 2 minutes long.")

    room = _active_room(db, room_id)
    prepared_for = _prepared_for(db, body.get("bookingId"), room_id, body.get("requests") or [])
    video_path = f"cleaning/{claims['uid']}/{video_id}"
    _check_video(video_path)

    ref = db.collection(Collection.ROOM_CLEANINGS).document(video_id)
    batch = db.batch()
    try:
        batch.create(ref, {
            "roomId": room_id,
            "roomNumber": str(room.get("number") or ""),
            "roomName": room.get("name") or "",
            "checklist": CleaningTask.value_list(),
            "videoPath": video_path,
            "durationSeconds": seconds,
            **prepared_for,
            "submittedBy": claims["uid"],
            "submittedByName": _name(claims),
            "submittedAt": firestore.SERVER_TIMESTAMP,
        })
        batch.delete(db.collection(Collection.CLEANING_ASSIGNMENTS).document(room_id))
        batch.commit()
    except AlreadyExists:
        # A retry after a lost reply is fine; using the video for anything else is not.
        saved = ref.get().to_dict() or {}
        if (saved.get("submittedBy"), saved.get("roomId")) != (claims["uid"], room_id):
            raise AdminError(409, "This video was already used. Please record a new one.")
    return {"cleaningId": video_id}
