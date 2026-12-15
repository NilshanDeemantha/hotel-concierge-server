from unittest.mock import MagicMock, patch

from google.api_core.exceptions import AlreadyExists

from concierge.handlers import answer_message as task
from concierge.runtime.effects import ReplyEffects
from concierge.tools import ToolContext, make_tools
from concierge.tools.hotel_tools import get_hotel_info
from dining import constants as dining_constants
from spa import menu
from spa.constants import SPA_HOURS, SPA_PDF


def test_the_spa_menu_link_is_under_the_menus_folder_of_our_bucket():
    assert SPA_PDF["url"].startswith(dining_constants.URL_PREFIX + "thambili-bay-spa-menu.pdf?alt=media&token=")


def test_the_spa_message_gives_the_hours_and_says_to_book_at_reception():
    assert SPA_HOURS in menu.SPA_MENU_TEXT and "LKR" in menu.SPA_MENU_TEXT and "reception" in menu.SPA_MENU_TEXT


@patch("spa.menu.chat.save_notice")
def test_send_saves_one_message_with_the_pdf_and_a_repeat_adds_nothing(save):
    message = {"conversationId": "c1", "uid": "u1"}
    menu.send(message, "m1")
    save.assert_called_once_with("c1", "u1", "m1-spa-menu", menu.SPA_MENU_TEXT, document=SPA_PDF)
    save.side_effect = AlreadyExists("done")
    menu.send(message, "m1")


def test_send_spa_menu_tool_marks_the_reply_on_the_website_and_on_whatsapp():
    for booking_only in (False, True):
        effects = ReplyEffects()
        tools = {f.__name__: f for f in make_tools(ToolContext("u1", "c1", "m1", effects=effects), booking_only=booking_only)}
        assert tools["send_spa_menu"]()["sent"] is True and effects.spa_menu is True


def test_hotel_info_points_xenia_to_the_tool_and_to_reception_for_bookings():
    spa = get_hotel_info("dining_and_activities")["spa"]
    assert "send_spa_menu" in spa and SPA_HOURS in spa and "reception" in spa


@patch("concierge.handlers.answer_message.spa_menu")
@patch("concierge.handlers.answer_message.payment_notices", new=MagicMock())
@patch("concierge.handlers.answer_message.chat")
@patch("concierge.handlers.answer_message.reply")
@patch("concierge.handlers.answer_message.firestore")
def test_answer_sends_the_spa_menu_after_the_reply(firestore, reply_mod, chat_mod, spa_mod):
    db = firestore.client()
    message = {"conversationId": "c1", "uid": "u1", "content": "what massages do you have"}
    db.collection().document().get().to_dict.return_value = message
    db.collection().document().get().exists = False
    reply_mod.FALLBACK, reply_mod.BOOKED_FALLBACK = "sorry", "booked"
    reply_mod.generate_reply.side_effect = lambda m, mid, effects: (setattr(effects, "spa_menu", True), "Sending it now.")[1]
    task.answer.__wrapped__(MagicMock(data={"messageId": "m1"}))
    chat_mod.save_reply.assert_called_once_with(message, "m1", "Sending it now.", images=[])
    spa_mod.send.assert_called_once_with(message, "m1")
