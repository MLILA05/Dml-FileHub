import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.types import Chat, Message
from app.main import HOME_TEXT, WELCOME_TEXT, start, navigate_home, uploads, result_menu, handle_tool
from app.sessions import FileRef, Session


def make_callback(action, chat_id=123, user_id=123, chat_type="private"):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=user_id),
        message=Message(message_id=1, date=datetime.now(timezone.utc),
                        chat=Chat(id=chat_id, type=chat_type)),
        data=f"home:{action}",
        answer=AsyncMock(),
    )


def test_start_has_real_inline_buttons():
    msg = SimpleNamespace(answer=AsyncMock())
    asyncio.run(start(msg))
    markup = msg.answer.call_args.kwargs["reply_markup"]
    buttons = [b.callback_data for row in markup.inline_keyboard for b in row]
    assert buttons == ["home:upload", "home:pdf", "home:image", "home:document", "home:extract", "home:account", "home:about", "home:help", "home:privacy", "home:cancel"]
    assert msg.answer.call_args.args[0] == WELCOME_TEXT


@pytest.mark.parametrize("action", ["upload", "pdf", "image", "document", "extract", "about", "help", "privacy", "menu"])
def test_home_navigation(monkeypatch, action):
    answer = AsyncMock()
    edit = AsyncMock()
    monkeypatch.setattr(Message, "answer", answer)
    monkeypatch.setattr(Message, "edit_text", edit)
    callback = make_callback(action)
    asyncio.run(navigate_home(callback))
    callback.answer.assert_awaited_once()
    assert answer.call_args.args[0] == (WELCOME_TEXT if action == "menu" else HOME_TEXT[action])
    assert answer.call_args.kwargs["reply_markup"].inline_keyboard
    edit.assert_not_awaited()


def test_home_cancel_only_removes_own_session(monkeypatch):
    monkeypatch.setattr(Message, "answer", AsyncMock())
    uploads.put(123, Session(FileRef("one", 12, "pdf")))
    uploads.put(456, Session(FileRef("two", 12, "pdf")))
    try:
        asyncio.run(navigate_home(make_callback("cancel")))
        assert uploads.get(123) is None
        assert uploads.get(456) is not None
    finally:
        uploads.clear()


def test_home_rejects_other_chat(monkeypatch):
    answer = AsyncMock()
    monkeypatch.setattr(Message, "answer", answer)
    callback = make_callback("cancel", chat_id=456)
    asyncio.run(navigate_home(callback))
    assert callback.answer.call_args.kwargs["show_alert"] is True
    answer.assert_not_awaited()


def test_result_menu_and_send_again(monkeypatch):
    buttons = [b.callback_data for row in result_menu().inline_keyboard for b in row]
    assert buttons == ["home:again", "home:menu", "home:cancel"]
    answer = AsyncMock()
    monkeypatch.setattr(Message, "answer", answer)
    uploads.put(123, Session(FileRef("old", 12, "pdf")))
    try:
        asyncio.run(navigate_home(make_callback("again")))
        assert uploads.get(123) is None
        assert answer.call_args.args[0] == HOME_TEXT["upload"]
    finally:
        uploads.clear()


def test_conversion_delivers_file_then_completion_menu(monkeypatch):
    answer = AsyncMock()
    deliver = AsyncMock()
    monkeypatch.setattr(Message, "answer", answer)
    monkeypatch.setattr("app.main._read_ref", AsyncMock(return_value=b"image"))
    monkeypatch.setattr("app.main.run_conversion", AsyncMock(return_value=(b"pdf", "pdf")))
    monkeypatch.setattr("app.main._deliver", deliver)
    state = Session(FileRef("image", 5, "image"))
    uploads.put(123, state)
    callback = make_callback("unused")
    callback.data = f"tool:{state.nonce}:pdf"
    try:
        asyncio.run(handle_tool(callback))
        deliver.assert_awaited_once()
        assert "Conversion complete" in answer.call_args.args[0]
        buttons = [b.callback_data for row in answer.call_args.kwargs["reply_markup"].inline_keyboard for b in row]
        assert buttons == ["home:again", "home:menu", "home:cancel"]
        assert uploads.get(123) is None
    finally:
        uploads.clear()


def test_live_home_menu_replaces_text_and_buttons(monkeypatch):
    from app.keyboards import KeyboardTracker
    from app.main import home_menu
    tracker = KeyboardTracker()
    monkeypatch.setattr("app.keyboards.tracker", tracker)
    tracker.remember(123, 1, home_menu(), menu_screen=True)
    callback = make_callback("upload")
    callback.message = callback.message.model_copy(update={
        "text": WELCOME_TEXT,
        "reply_markup": home_menu(),
    })
    answer = AsyncMock()
    edit = AsyncMock(return_value=callback.message)
    monkeypatch.setattr(Message, "answer", answer)
    monkeypatch.setattr(Message, "edit_text", edit)
    asyncio.run(navigate_home(callback))
    edit.assert_awaited_once()
    assert edit.call_args.args[0] == HOME_TEXT["upload"]
    assert edit.call_args.kwargs["reply_markup"].inline_keyboard
    answer.assert_not_awaited()
    assert tracker.latest[123] == 1
