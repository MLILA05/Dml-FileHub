"""Bounded, short-lived sessions holding Telegram file references, not file content."""
from dataclasses import dataclass, field
import secrets
import time

@dataclass(frozen=True)
class FileRef:
    file_id: str
    size: int
    kind: str
    name: str = 'file.pdf'

@dataclass
class Session:
    source: FileRef
    nonce: str = field(default_factory=lambda: secrets.token_hex(8))
    touched: float = field(default_factory=time.monotonic)
    merge: list[FileRef] = field(default_factory=list)
    waiting: bool = False
    renaming: bool = False

    def touch(self):
        self.touched = time.monotonic()

class SessionStore:
    def __init__(self, ttl=300, capacity=500):
        self.ttl = ttl
        self.capacity = capacity
        self.items: dict[int, Session] = {}

    def prune(self):
        now = time.monotonic()
        for uid in [uid for uid, s in self.items.items() if now - s.touched >= self.ttl]:
            self.items.pop(uid, None)

    def get(self, uid):
        self.prune()
        return self.items.get(uid)

    def put(self, uid, session):
        self.prune()
        if uid not in self.items and len(self.items) >= self.capacity:
            oldest = min(self.items, key=lambda key: self.items[key].touched)
            self.items.pop(oldest)
        self.items[uid] = session

    def remove(self, uid, expected=None):
        if expected is None or self.items.get(uid) is expected:
            self.items.pop(uid, None)

    def clear(self):
        self.items.clear()
