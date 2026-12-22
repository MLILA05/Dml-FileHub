import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import AnswerCallbackQuery
from aiogram.types import Chat, Message
from app import main, admin
from app.callbacks import acknowledge
from app.config import Settings
from app.sessions import FileRef, Session


def expired():
    return TelegramBadRequest(
        method=AnswerCallbackQuery(callback_query_id="test"),
        message="Bad Request: query is too old and response timeout expired or query ID is invalid",
    )


def stale_callback(data):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=Message(message_id=1, date=datetime.now(timezone.utc),
                        chat=Chat(id=123, type="private")),
        data=data, answer=AsyncMock(side_effect=expired()),
    )


def test_expired_home_does_not_reply(monkeypatch):
    answer = AsyncMock()
    monkeypatch.setattr(Message, "answer", answer)
    asyncio.run(main.navigate_home(stale_callback("home:menu")))
    answer.assert_not_awaited()


@pytest.mark.parametrize("action", ["cancel", "rename", "merge", "compress"])
def test_expired_tool_preserves_session_and_quota(monkeypatch, action):
    quota = AsyncMock(return_value=True)
    monkeypatch.setattr(main, "quota_allowed", quota)
    state = Session(FileRef("file", 100, "pdf"))
    main.uploads.put(123, state)
    try:
        asyncio.run(main.handle_tool(stale_callback(f"tool:{state.nonce}:{action}")))
        assert main.uploads.get(123) is state
        assert not state.waiting and not state.renaming
        quota.assert_not_awaited()
        assert not main.sem.locked()
    finally:
        main.uploads.clear()


def test_expired_admin_does_not_run_action(monkeypatch):
    monkeypatch.setattr(admin, "settings", Settings(admin_ids="123"))
    fake_store = SimpleNamespace(enabled=True, call=AsyncMock())
    monkeypatch.setattr(admin, "store", fake_store)
    asyncio.run(admin.admin_action(stale_callback("admin:maint:on")))
    fake_store.call.assert_not_awaited()


def test_unrelated_bad_request_is_not_swallowed():
    callback = stale_callback("home:menu")
    callback.answer.side_effect = TelegramBadRequest(
        method=AnswerCallbackQuery(callback_query_id="test"),
        message="Bad Request: unrelated invalid parameter",
    )
    with pytest.raises(TelegramBadRequest):
        asyncio.run(acknowledge(callback))
