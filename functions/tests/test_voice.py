from unittest.mock import MagicMock, patch

import flask
import pytest
from werkzeug.test import EnvironBuilder

import main
from concierge.constants import VOICE_NOT_UNDERSTOOD, VOICE_PLACEHOLDER
from concierge.handlers import answer_message as task
from concierge.runtime import voice
from core.config import MAX_VOICE_BYTES, STORAGE_OBJECT_BASE
from core.errors import ChatError
from fakes import Db, Ref, Store
from whatsapp import client, inbound
from whatsapp.constants import VOICE_TOO_LONG_REPLY

app = flask.Flask(__name__)
OWN = f"{STORAGE_OBJECT_BASE}voice%2Fu1%2Fa1b2.webm?alt=media&token=t1"


def bucket_with(content_type="audio/webm;codecs=opus", size=1000, exists=True):
    bucket = MagicMock()
    bucket.get_blob.return_value = MagicMock(content_type=content_type, size=size) if exists else None
    return bucket


# --- browser uploads --------------------------------------------------------------------------------------------

@patch("concierge.runtime.voice._bucket")
def test_an_upload_is_accepted_only_as_audio_in_the_guests_own_folder(bucket):
    bucket.return_value = bucket_with()
    assert voice.validate_upload({"voiceUrl": OWN}, "u1") == {
        "url": OWN, "path": "voice/u1/a1b2.webm", "mimeType": "audio/webm"}
    bucket.return_value.get_blob.assert_called_once_with("voice/u1/a1b2.webm")

    for bad in [
        None, {}, {"voiceUrl": 5},
        {"voiceUrl": OWN.replace("u1", "u2")},                      # another guest's folder
        {"voiceUrl": f"{STORAGE_OBJECT_BASE}rooms%2Fr1%2Fx.jpg"},   # not a voice note
        {"voiceUrl": f"{STORAGE_OBJECT_BASE}voice%2Fu1%2F..%2Fu2%2Fx"},
        {"voiceUrl": f"{STORAGE_OBJECT_BASE}voice%2Fu1%2F"},
        {"voiceUrl": "https://evil.example/voice%2Fu1%2Fx"},
    ]:
        with pytest.raises(ChatError):
            voice.validate_upload(bad, "u1")

    for stored in [bucket_with(content_type="image/png"), bucket_with(size=MAX_VOICE_BYTES + 1), bucket_with(exists=False)]:
        bucket.return_value = stored
        with pytest.raises(ChatError):
            voice.validate_upload({"voiceUrl": OWN}, "u1")


@patch("concierge.handlers.send_message.enqueue_answer")
@patch("concierge.handlers.send_message.chat.add_user_message")
@patch("concierge.handlers.send_message.voice.validate_upload")
@patch("core.http.auth.verify_id_token")
def test_send_message_saves_a_voice_note_and_queues_xenia(verify, validate, add, enqueue):
    verify.return_value = {"uid": "u1"}
    validate.return_value = {"url": OWN, "path": "voice/u1/a1b2.webm", "mimeType": "audio/webm"}
    add.return_value = {"messageId": "m1", "conversationId": "c1"}
    builder = EnvironBuilder(method="POST", path="/", json={"voiceUrl": OWN},
                             headers={"Origin": "http://localhost:3000", "Authorization": "Bearer good"})
    with app.request_context(builder.get_environ()):
        response = main.send_message(flask.request)
    assert response.status_code == 201
    validate.assert_called_once_with({"voiceUrl": OWN}, "u1")
    add.assert_called_once_with("u1", VOICE_PLACEHOLDER, voice=validate.return_value)
    enqueue.assert_called_once_with("m1")


# --- transcription ----------------------------------------------------------------------------------------------

VOICE_MESSAGE = {"conversationId": "c1", "uid": "u1", "content": VOICE_PLACEHOLDER,
                 "voice": {"url": OWN, "path": "voice/u1/a1b2.webm", "mimeType": "audio/mp4"}}


@pytest.mark.parametrize("spoken, content", [(" Book room 201 for tonight ", "Book room 201 for tonight"),
                                             ("", VOICE_PLACEHOLDER)])
@patch("concierge.runtime.voice.firestore")
@patch("concierge.runtime.voice.GEMINI_API_KEY")
@patch("concierge.runtime.voice.genai.Client")
@patch("concierge.runtime.voice._bucket")
def test_transcribe_saves_the_transcript_and_uses_it_as_the_message_text(bucket, gemini, key, firestore, spoken, content):
    bucket().blob().download_as_bytes.return_value = b"audio"
    gemini().models.generate_content.return_value = MagicMock(text=spoken)
    updated = voice.transcribe("m1", VOICE_MESSAGE)

    assert updated["content"] == content and updated["voice"]["transcript"] == spoken.strip()
    audio_part = gemini().models.generate_content.call_args.kwargs["contents"][0]
    assert audio_part.inline_data.mime_type == "audio/m4a"  # Safari's MP4 recordings, as Gemini names them
    saved = firestore.client().collection().document().update.call_args.args[0]
    assert saved == {"voice.transcript": spoken.strip(), **({"content": content} if spoken else {})}


def run_answer(message, transcribed=None, waiting=False):
    with patch("concierge.handlers.answer_message.firestore") as firestore, \
            patch("concierge.handlers.answer_message.chat") as chat_mod, \
            patch("concierge.handlers.answer_message.reply") as reply_mod, \
            patch("concierge.handlers.answer_message.payment_notices", new=MagicMock()), \
            patch("concierge.handlers.answer_message.escalation.is_waiting", return_value=waiting), \
            patch("concierge.handlers.answer_message.voice.transcribe") as transcribe:
        db = firestore.client()
        db.collection().document().get().to_dict.return_value = message
        db.collection().document().get().exists = False
        if isinstance(transcribed, Exception):
            transcribe.side_effect = transcribed
        else:
            transcribe.return_value = transcribed
        reply_mod.generate_reply.return_value = "Room 201 is yours."
        task.answer.__wrapped__(MagicMock(data={"messageId": "m1"}))
        return transcribe, reply_mod, chat_mod


def heard(text):
    return {**VOICE_MESSAGE, "content": text or VOICE_PLACEHOLDER, "voice": {**VOICE_MESSAGE["voice"], "transcript": text}}


def test_xenia_answers_the_transcript_of_a_voice_note():
    transcribe, reply_mod, chat_mod = run_answer(VOICE_MESSAGE, transcribed=heard("Book room 201"))
    transcribe.assert_called_once_with("m1", VOICE_MESSAGE)
    assert reply_mod.generate_reply.call_args.args[0]["content"] == "Book room 201"
    assert chat_mod.save_reply.call_args.args[2] == "Room 201 is yours."


@pytest.mark.parametrize("transcribed", [heard(""), RuntimeError("quota")])
def test_a_voice_note_without_clear_speech_gets_a_please_repeat_reply_instead_of_xenia(transcribed):
    _, reply_mod, chat_mod = run_answer(VOICE_MESSAGE, transcribed=transcribed)
    reply_mod.generate_reply.assert_not_called()
    chat_mod.save_reply.assert_called_once()
    assert chat_mod.save_reply.call_args.args[2] == VOICE_NOT_UNDERSTOOD


def test_a_voice_note_is_transcribed_for_staff_even_while_they_own_the_chat():
    transcribe, reply_mod, chat_mod = run_answer(VOICE_MESSAGE, transcribed=heard("Is anyone there?"), waiting=True)
    transcribe.assert_called_once()
    reply_mod.generate_reply.assert_not_called()
    chat_mod.save_reply.assert_not_called()


def test_a_transcribed_voice_note_is_not_transcribed_again():
    transcribe, reply_mod, _ = run_answer(heard("Book room 201"))
    transcribe.assert_not_called()
    reply_mod.generate_reply.assert_called_once()


# --- WhatsApp ---------------------------------------------------------------------------------------------------

def audio_message(message_id="wamid.V1"):
    return {"from": "94774249582", "id": message_id, "type": "audio",
            "audio": {"id": "media-1", "mime_type": "audio/ogg; codecs=opus", "voice": True}}


def whatsapp_guest(store):
    store.put("conversations/c1", {"uid": "u1", "messageCount": 0})
    return {"uid": "u1", "conversation_ref": Ref(store, "conversations/c1"),
            "whatsapp": {"waId": "94774249582", "closedAt": None}, "registered": False}


@pytest.fixture(autouse=True)
def reset_rate_limit():
    inbound.rate_limiter.reset()


@patch("whatsapp.inbound.voice.save")
@patch("whatsapp.inbound.client.download_media")
@patch("whatsapp.inbound.enqueue_answer")
@patch("whatsapp.inbound.guests.find_or_create_guest")
def test_a_whatsapp_voice_note_is_stored_saved_and_queued_once(find, enqueue, download, save):
    store = Store()
    find.return_value = whatsapp_guest(store)
    download.return_value = (b"ogg", "audio/ogg; codecs=opus")
    save.return_value = {"url": OWN, "path": "voice/u1/x", "mimeType": "audio/ogg"}
    inbound.receive(Db(store), audio_message(), "Nimal")

    download.assert_called_once_with("media-1", MAX_VOICE_BYTES)
    save.assert_called_once_with("u1", b"ogg", "audio/ogg; codecs=opus")
    doc_id = inbound.message_doc_id("wamid.V1")
    saved = store.docs[f"messages/{doc_id}"]
    assert saved["content"] == VOICE_PLACEHOLDER and saved["voice"] == save.return_value
    assert saved["channel"] == "whatsapp"
    enqueue.assert_called_once_with(doc_id)

    inbound.receive(Db(store), audio_message(), "Nimal")  # Meta delivers it again
    download.assert_called_once()
    enqueue.assert_called_once()


@patch("whatsapp.guests.chat.save_notice")
@patch("whatsapp.inbound.client.download_media", side_effect=client.MediaTooLarge("media-1"))
@patch("whatsapp.inbound.enqueue_answer")
@patch("whatsapp.inbound.guests.find_or_create_guest")
def test_a_too_long_whatsapp_voice_note_gets_a_fixed_reply(find, enqueue, download, save_notice):
    store = Store()
    find.return_value = whatsapp_guest(store)
    inbound.receive(Db(store), audio_message(), "Nimal")
    enqueue.assert_not_called()
    assert save_notice.call_args.args[3] == VOICE_TOO_LONG_REPLY
    assert "voice" not in store.docs[f"messages/{inbound.message_doc_id('wamid.V1')}"]


@patch("whatsapp.client.WHATSAPP_ACCESS_TOKEN")
@patch("whatsapp.client.urllib.request.urlopen")
def test_media_over_the_limit_is_never_downloaded(urlopen, token):
    urlopen.return_value.__enter__.return_value.read.return_value = b'{"url": "https://x", "file_size": 999999999}'
    with pytest.raises(client.MediaTooLarge):
        client.download_media("media-1", MAX_VOICE_BYTES)
    assert urlopen.call_count == 1
