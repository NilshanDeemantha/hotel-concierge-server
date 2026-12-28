"""Checks and saves a room cleaning submission, and records an admin's decision on it."""

from firebase_admin import firestore, storage
from google.api_core.exceptions import AlreadyExists

from admin.constants import ROOM_ID_RE
from cleaning.constants import MAX_NOTE_CHARS, MAX_VIDEO_BYTES, MAX_VIDEO_SECONDS, MIN_VIDEO_SECONDS, VIDEO_ID_RE
from core.config import STORAGE_BUCKET
from core.enums import CleaningStatus, CleaningTask, Collection
from core.errors import AdminError
from repositories import rooms_repo


def _matches(pattern, value: object) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _name(claims: dict) -> str:
    return claims.get("name") or claims.get("email") or ""


def _check_video(path: str) -> None:
    """Checks the file staff uploaded straight to Storage. It proves type and size, never the real length."""
    blob = storage.bucket(STORAGE_BUCKET).get_blob(path)
    if blob is None or not (blob.content_type or "").startswith("video/") or not 0 < (blob.size or 0) <= MAX_VIDEO_BYTES:
        raise AdminError(400, "The video did not upload correctly. Please upload it again.")


def submit_cleaning(db, body: dict, claims: dict) -> dict:
    """Saves `roomCleanings/{videoId}`: one video makes one submission, which staff cannot change afterwards."""
    room_id, video_id = body.get("roomId"), body.get("videoId")
    checklist, seconds = body.get("checklist"), body.get("durationSeconds")
    if not _matches(ROOM_ID_RE, room_id):
        raise AdminError(400, "Pick a room first.")
    if not _matches(VIDEO_ID_RE, video_id):
        raise AdminError(400, "Record and upload a video of the room first.")
    if not isinstance(checklist, list) or sorted(map(str, checklist)) != sorted(CleaningTask):
        raise AdminError(400, "Tick every item on the checklist first.")
    # The length is what the page measured while recording: the server cannot prove it without decoding the video.
    if type(seconds) is not int or not MIN_VIDEO_SECONDS <= seconds <= MAX_VIDEO_SECONDS:
        raise AdminError(400, "The video must be between 30 seconds and 2 minutes long.")

    room = rooms_repo.get_room(db, room_id)
    if not room or room.get("active") is not True:
        raise AdminError(404, "This room could not be found.")
    video_path = f"cleaning/{claims['uid']}/{video_id}"
    _check_video(video_path)

    ref = db.collection(Collection.ROOM_CLEANINGS).document(video_id)
    try:
        ref.create({
            "roomId": room_id,
            "roomNumber": str(room.get("number") or ""),
            "roomName": room.get("name") or "",
            "checklist": CleaningTask.value_list(),
            "videoPath": video_path,
            "durationSeconds": seconds,
            "status": CleaningStatus.SUBMITTED.value,
            "submittedBy": claims["uid"],
            "submittedByName": _name(claims),
            "submittedAt": firestore.SERVER_TIMESTAMP,
        })
    except AlreadyExists:
        # A retry after a lost reply is fine; using the video for anything else is not.
        saved = ref.get().to_dict() or {}
        if (saved.get("submittedBy"), saved.get("roomId"), saved.get("status")) != (
            claims["uid"], room_id, CleaningStatus.SUBMITTED.value
        ):
            raise AdminError(409, "This video was already used. Please record a new one.")
    return {"cleaningId": video_id}


def _review_tx(tx, ref, update: dict) -> None:
    saved = ref.get(transaction=tx)
    if not saved.exists:
        raise AdminError(404, "This cleaning could not be found.")
    if saved.to_dict().get("status") != CleaningStatus.SUBMITTED:
        raise AdminError(409, "This cleaning was already checked.")
    tx.update(ref, update)


def review_cleaning(db, body: dict, claims: dict) -> dict:
    """Marks a submission approved, or sent back with a note saying what to clean and film again."""
    cleaning_id, approved, note = body.get("cleaningId"), body.get("approved"), body.get("note", "")
    if not _matches(VIDEO_ID_RE, cleaning_id):
        raise AdminError(400, "Invalid cleaning id.")
    if not isinstance(approved, bool):
        raise AdminError(400, "approved must be true or false.")
    note = note.strip() if isinstance(note, str) else ""
    if len(note) > MAX_NOTE_CHARS or not (approved or note):
        raise AdminError(400, f"Write what needs to be cleaned again, in up to {MAX_NOTE_CHARS} characters.")

    status = (CleaningStatus.APPROVED if approved else CleaningStatus.SENT_BACK).value
    firestore.transactional(_review_tx)(
        db.transaction(),
        db.collection(Collection.ROOM_CLEANINGS).document(cleaning_id),
        {
            "status": status,
            "reviewNote": note,
            "reviewedBy": claims["uid"],
            "reviewedByName": _name(claims),
            "reviewedAt": firestore.SERVER_TIMESTAMP,
        },
    )
    return {"cleaningId": cleaning_id, "status": status}
