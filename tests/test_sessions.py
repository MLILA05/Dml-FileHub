from app.sessions import FileRef, Session, SessionStore
from app.main import BoundedBuffer, MAX_BYTES, menu
from app.processing import ProcessingError
import pytest

def ref(file_id='one'):
    return FileRef(file_id, 12, 'pdf')

def test_sessions_are_reference_only_and_expire():
    store = SessionStore(ttl=300)
    first = Session(ref())
    store.put(1, first)
    assert store.get(1) is first
    assert store.get(2) is None
    assert not hasattr(first, 'raw')
    first.touched -= 301
    assert store.get(1) is None

def test_capacity_and_safe_replacement():
    store = SessionStore(capacity=2)
    old = Session(ref())
    store.put(1, old)
    old.touched -= 10
    store.put(2, Session(ref('two')))
    store.put(3, Session(ref('three')))
    assert store.get(1) is None
    replacement = Session(ref('new'))
    store.put(2, replacement)
    store.remove(2, old)
    assert store.get(2) is replacement

def test_unique_buttons_and_bounded_download(monkeypatch):
    a, b = Session(ref()), Session(ref())
    assert a.nonce != b.nonce
    button = menu('pdf', a.nonce).inline_keyboard[0][0]
    assert a.nonce in button.callback_data and b.nonce not in button.callback_data
    monkeypatch.setattr('app.main.MAX_BYTES', 4)
    with BoundedBuffer() as buf:
        buf.write(b'1234')
        with pytest.raises(ProcessingError):
            buf.write(b'5')

def test_health_and_unconfigured_webhook(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.config import Settings
    monkeypatch.setattr('app.main.settings', Settings(mongodb_uri="", bot_mode='webhook', bot_token='', webhook_secret=''))
    with TestClient(app) as client:
        assert client.get('/health').status_code == 200
        assert client.get('/health').json()['service'] == 'Dml FileHub'
        assert client.post('/telegram/webhook', json={}).status_code == 503

def test_stale_callback_cannot_process_new_file(monkeypatch):
    import asyncio
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from aiogram.types import Chat, Message
    from app.main import handle_tool, uploads
    old, new = Session(ref('old')), Session(ref('new'))
    uploads.put(123, new)
    query = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=Message(message_id=1, date=datetime.now(timezone.utc),
                        chat=Chat(id=123, type='private')),
        data=f'tool:{old.nonce}:rotate',
        answer=AsyncMock(),
    )
    asyncio.run(handle_tool(query))
    assert query.answer.call_args.kwargs['show_alert'] is True
    assert uploads.get(123) is new
    uploads.clear()
