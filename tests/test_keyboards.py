import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import EditMessageReplyMarkup, EditMessageText
from aiogram.types import Chat, Message, InlineKeyboardMarkup, InlineKeyboardButton
from app.keyboards import KeyboardTracker


def menu():
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Menu", callback_data="home:menu")]])


def message(chat_id, mid):
    return Message(message_id=mid, date=datetime.now(timezone.utc), chat=Chat(id=chat_id, type="private"))


def source(chat_id, replies, mid=1, markup=None, bot=None):
    return SimpleNamespace(chat=SimpleNamespace(id=chat_id, type="private"), message_id=mid,
                           reply_markup=markup, answer=AsyncMock(side_effect=replies),
                           bot=bot or SimpleNamespace(edit_message_reply_markup=AsyncMock()))


def test_only_latest_keyboard_survives():
    tracker = KeyboardTracker()
    src = source(123, [message(123, 10), message(123, 11), message(123, 12)])

    async def run():
        await tracker.reply(src, "First", reply_markup=menu())
        await tracker.reply(src, "Next", reply_markup=menu())
        await tracker.reply(src, "Plain reply")

    asyncio.run(run())
    assert [c.kwargs["message_id"] for c in src.bot.edit_message_reply_markup.await_args_list] == [10, 11]
    assert all(c.kwargs["chat_id"] == 123 and c.kwargs["reply_markup"] is None
               for c in src.bot.edit_message_reply_markup.await_args_list)
    assert tracker.latest[123] is None


def test_legacy_clicked_menu_and_chat_isolation():
    tracker = KeyboardTracker()
    one = source(123, [message(123, 11)], mid=10, markup=menu())
    two = source(456, [message(456, 12)])
    async def run():
        await tracker.reply(one, "New", reply_markup=menu())
        await tracker.reply(two, "Another", reply_markup=menu())
    asyncio.run(run())
    one.bot.edit_message_reply_markup.assert_awaited_once_with(chat_id=123, message_id=10, reply_markup=None)
    two.bot.edit_message_reply_markup.assert_not_awaited()
    assert tracker.latest[123] == 11 and tracker.latest[456] == 12


def test_failed_new_reply_preserves_previous_button():
    tracker = KeyboardTracker()
    src = source(123, [message(123, 10), RuntimeError("send failed")])
    async def run():
        await tracker.reply(src, "First", reply_markup=menu())
        with pytest.raises(RuntimeError, match="send failed"):
            await tracker.reply(src, "Next", reply_markup=menu())
    asyncio.run(run())
    assert len(src.bot.edit_message_reply_markup.await_args_list) == 2
    assert src.bot.edit_message_reply_markup.await_args_list[0].kwargs['reply_markup'] is None
    assert src.bot.edit_message_reply_markup.await_args_list[1].kwargs['reply_markup'] == menu()
    assert tracker.latest[123] == 10


def test_previous_keyboard_loaded_from_database(monkeypatch):
    tracker = KeyboardTracker()
    fake_store = SimpleNamespace(enabled=True, get_keyboard=object(), set_keyboard=object(),
                                 call=AsyncMock(side_effect=[(42, False), None]))
    monkeypatch.setattr("app.keyboards.store", fake_store)
    src = source(123, [message(123, 43)])
    asyncio.run(tracker.reply(src, "New", reply_markup=menu()))
    src.bot.edit_message_reply_markup.assert_awaited_once_with(chat_id=123, message_id=42, reply_markup=None)
    assert fake_store.call.await_args_list[1].args == (fake_store.set_keyboard, 123, 43, False)



def test_collapse_before_new_reply_without_editing_text():
    tracker = KeyboardTracker()
    events = []
    src = source(123, [], mid=10, markup=menu())
    src.edit_text = AsyncMock()
    src.delete = AsyncMock()

    async def edit(**kwargs):
        events.append(("collapse", kwargs["message_id"], kwargs["reply_markup"]))

    async def send(*args, **kwargs):
        events.append(("reply", args[0]))
        return message(123, 11)

    src.bot.edit_message_reply_markup = AsyncMock(side_effect=edit)
    src.answer = AsyncMock(side_effect=send)
    asyncio.run(tracker.reply(src, "Next menu", reply_markup=menu()))
    assert events == [("collapse", 10, None), ("reply", "Next menu")]
    src.edit_text.assert_not_awaited()
    src.delete.assert_not_awaited()
    assert tracker.latest[123] == 11


def test_cleanup_error_does_not_prevent_next_reply():
    tracker = KeyboardTracker()
    src = source(123, [message(123, 11)], mid=10, markup=menu())
    src.bot.edit_message_reply_markup = AsyncMock(side_effect=TelegramBadRequest(
        method=EditMessageReplyMarkup(chat_id=123, message_id=10),
        message="Bad Request: message to edit not found"))
    asyncio.run(tracker.reply(src, "Next menu", reply_markup=menu()))
    src.answer.assert_awaited_once()
    assert tracker.latest[123] == 11


def test_current_navigation_edits_in_place():
    tracker = KeyboardTracker()
    tracker.remember(123, 10, menu_screen=True)
    src = source(123, [], mid=10, markup=menu())
    src.text = "Old menu"
    src.edit_text = AsyncMock(return_value=message(123, 10))
    asyncio.run(tracker.reply(src, "Next menu", reply_markup=menu(), navigate=True, menu_screen=True))
    src.edit_text.assert_awaited_once()
    src.answer.assert_not_awaited()
    src.bot.edit_message_reply_markup.assert_not_awaited()
    assert tracker.latest[123] == 10


def test_old_menu_or_result_sends_fresh_message():
    tracker = KeyboardTracker()
    tracker.remember(123, 20, menu_screen=False)
    src = source(123, [message(123, 21)], mid=20, markup=menu())
    src.text = "Conversion complete"
    src.edit_text = AsyncMock()
    asyncio.run(tracker.reply(src, "Main menu", reply_markup=menu(), navigate=True, menu_screen=True))
    src.edit_text.assert_not_awaited()
    src.answer.assert_awaited_once()
    src.bot.edit_message_reply_markup.assert_awaited_once_with(chat_id=123, message_id=20, reply_markup=None)
    assert tracker.latest[123] == 21 and 123 in tracker.screens


def test_old_navigation_does_not_edit_history():
    tracker = KeyboardTracker()
    tracker.remember(123, 30, menu_screen=True)
    src = source(123, [message(123, 31)], mid=10, markup=menu())
    src.text = "Old menu"
    src.edit_text = AsyncMock()
    asyncio.run(tracker.reply(src, "Main menu", reply_markup=menu(), navigate=True, menu_screen=True))
    src.edit_text.assert_not_awaited()
    assert {c.kwargs["message_id"] for c in src.bot.edit_message_reply_markup.await_args_list} == {10, 30}
    assert tracker.latest[123] == 31


def test_unchanged_menu_does_not_duplicate():
    tracker = KeyboardTracker()
    tracker.remember(123, 10, menu_screen=True)
    src = source(123, [], mid=10, markup=menu())
    src.text = "Same"
    src.edit_text = AsyncMock(side_effect=TelegramBadRequest(
        method=EditMessageText(text="Same", chat_id=123, message_id=10),
        message="Bad Request: message is not modified"))
    asyncio.run(tracker.reply(src, "Same", reply_markup=menu(), navigate=True, menu_screen=True))
    src.answer.assert_not_awaited()
    assert tracker.latest[123] == 10


def test_failed_edit_replies_fresh():
    tracker = KeyboardTracker()
    tracker.remember(123, 10, menu_screen=True)
    src = source(123, [message(123, 11)], mid=10, markup=menu())
    src.text = "Old"
    src.edit_text = AsyncMock(side_effect=TelegramBadRequest(
        method=EditMessageText(text="New", chat_id=123, message_id=10),
        message="Bad Request: message to edit not found"))
    asyncio.run(tracker.reply(src, "New", reply_markup=menu(), navigate=True, menu_screen=True))
    src.answer.assert_awaited_once()
    assert tracker.latest[123] == 11
