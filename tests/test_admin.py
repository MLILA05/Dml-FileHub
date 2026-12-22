import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from app import admin
from app.config import Settings


def test_admin_default_denied(monkeypatch):
    monkeypatch.setattr(admin, "settings", Settings(admin_ids=""))
    msg = SimpleNamespace(from_user=SimpleNamespace(id=123),
                          chat=SimpleNamespace(type="private", id=123),
                          answer=AsyncMock())
    asyncio.run(admin.admin(msg))
    assert "restricted" in msg.answer.call_args.args[0]


def test_owner_check_and_stats(monkeypatch):
    monkeypatch.setattr(admin, "settings", Settings(admin_ids="123"))
    assert admin.is_admin(123)
    assert not admin.is_admin(456)
    msg = SimpleNamespace(answer=AsyncMock())
    stats = {"users": 7, "active": 4, "blocked": 1, "jobs": 2, "success": 1, "files": 3}
    call = AsyncMock(side_effect=[stats, {"maintenance": False, "limit": 20}])
    monkeypatch.setattr(admin.store, "call", call)
    asyncio.run(admin.panel(msg))
    assert "Total users: 7" in msg.answer.call_args.args[0]
    assert "Success rate: 50.0%" in msg.answer.call_args.args[0]
    assert len([b for row in msg.answer.call_args.kwargs["reply_markup"].inline_keyboard for b in row]) == 9
