import asyncio
from unittest.mock import AsyncMock, Mock
from fastapi.testclient import TestClient
import pytest
from app.config import Settings
from app import main


def test_polling_transport_and_shutdown(monkeypatch):
    fake_bot = Mock()
    fake_bot.get_me = AsyncMock()
    fake_bot.set_my_commands = AsyncMock()
    fake_bot.delete_webhook = AsyncMock()
    fake_bot.session.close = AsyncMock()
    fake_dispatcher = Mock()
    fake_dispatcher.resolve_used_update_types.return_value = ["message"]
    events = {}

    async def start(*args, **kwargs):
        events["stop"] = asyncio.Event()
        await events["stop"].wait()

    async def stop():
        events["stop"].set()

    fake_dispatcher.start_polling = AsyncMock(side_effect=start)
    fake_dispatcher.stop_polling = AsyncMock(side_effect=stop)
    monkeypatch.setattr(main, "settings", Settings(mongodb_uri="", bot_mode="polling", bot_token="123:fake", webhook_secret="secret"))
    monkeypatch.setattr(main, "Bot", Mock(return_value=fake_bot))
    monkeypatch.setattr(main, "dispatcher", fake_dispatcher)
    with TestClient(main.app) as client:
        assert client.get("/health").json()["mode"] == "polling"
        assert client.post("/telegram/webhook", json={}).status_code == 503
        fake_bot.get_me.assert_awaited_once()
        fake_bot.set_my_commands.assert_awaited_once()
        fake_bot.delete_webhook.assert_awaited_once_with(drop_pending_updates=False)
        fake_dispatcher.start_polling.assert_awaited_once()
        assert fake_dispatcher.start_polling.call_args.kwargs["handle_as_tasks"] is False
    fake_dispatcher.stop_polling.assert_awaited_once()
    fake_bot.session.close.assert_awaited_once()


def test_polling_requires_token(monkeypatch):
    monkeypatch.setattr(main, "settings", Settings(mongodb_uri="", bot_mode="polling", bot_token=""))
    with pytest.raises(ValueError, match="BOT_TOKEN"):
        with TestClient(main.app):
            pass
