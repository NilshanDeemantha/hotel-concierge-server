"""Guest voice notes: checks browser uploads, stores WhatsApp audio, and transcribes both with Gemini."""

import uuid
from urllib.parse import quote, unquote

from firebase_admin import firestore, storage
from google import genai
from google.genai import types

from concierge.constants import MODEL, TRANSCRIBE_PROMPT, TRANSCRIPT_MAX_OUTPUT_TOKENS
from concierge.runtime.reply import GEMINI_API_KEY
from core.config import MAX_VOICE_BYTES, STORAGE_BUCKET, STORAGE_OBJECT_BASE
from core.enums import Collection
from core.errors import ChatError

UPLOAD_ERROR = "That voice message could not be sent. Please record it again."
# Gemini calls MP4 audio (Safari's recordings) audio/m4a.
GEMINI_TYPES = {"audio/mp4": "audio/m4a", "audio/x-m4a": "audio/m4a"}


def _bucket():
    return storage.bucket(STORAGE_BUCKET)


def _folder(uid: str) -> str:
    return f"voice/{uid}/"


def _base_type(content_type: str | None) -> str:
    """`audio/webm;codecs=opus` -> `audio/webm`."""
    return (content_type or "").split(";")[0].strip().lower()


def validate_upload(data: object, uid: str) -> dict:
    """Checks a browser upload is an audio file in the guest's own voice folder; returns the message's `voice` field."""
    url = data.get("voiceUrl") if isinstance(data, dict) else None
    if not isinstance(url, str) or not url.startswith(STORAGE_OBJECT_BASE + quote(_folder(uid), safe="")):
        raise ChatError(400, UPLOAD_ERROR)
    path = unquote(url[len(STORAGE_OBJECT_BASE):].split("?", 1)[0])
    name = path[len(_folder(uid)):]
    if not path.startswith(_folder(uid)) or not name or "/" in name:
        raise ChatError(400, UPLOAD_ERROR)
    blob = _bucket().get_blob(path)
    mime_type = _base_type(blob.content_type if blob else None)
    if blob is None or not mime_type.startswith("audio/") or (blob.size or 0) > MAX_VOICE_BYTES:
        raise ChatError(400, UPLOAD_ERROR)
    return {"url": url, "path": path, "mimeType": mime_type}


def save(uid: str, audio: bytes, content_type: str) -> dict:
    """Stores audio the server received (WhatsApp) as the guest's voice note, with a download link like an upload's."""
    mime_type = _base_type(content_type)
    path = f"{_folder(uid)}{uuid.uuid4().hex}"
    token = str(uuid.uuid4())
    blob = _bucket().blob(path)
    blob.metadata = {"firebaseStorageDownloadTokens": token}
    blob.upload_from_string(audio, content_type=mime_type)
    url = f"{STORAGE_OBJECT_BASE}{quote(path, safe='')}?alt=media&token={token}"
    return {"url": url, "path": path, "mimeType": mime_type}


def transcribe(message_id: str, message: dict) -> dict:
    """Transcribes the message's voice note and saves the transcript, which also becomes the message text when it
    holds speech. Returns the updated message."""
    voice = message["voice"]
    audio = _bucket().blob(voice["path"]).download_as_bytes()
    response = genai.Client(api_key=GEMINI_API_KEY.value).models.generate_content(
        model=MODEL,
        contents=[
            types.Part.from_bytes(data=audio, mime_type=GEMINI_TYPES.get(voice["mimeType"], voice["mimeType"])),
            TRANSCRIBE_PROMPT,
        ],
        config=types.GenerateContentConfig(max_output_tokens=TRANSCRIPT_MAX_OUTPUT_TOKENS),
    )
    transcript = (response.text or "").strip()
    text = {"content": transcript} if transcript else {}
    firestore.client().collection(Collection.MESSAGES).document(message_id).update({"voice.transcript": transcript, **text})
    return {**message, **text, "voice": {**voice, "transcript": transcript}}
