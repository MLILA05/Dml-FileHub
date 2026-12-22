"""Keep only the latest inline keyboard in each private bot conversation."""
import asyncio
import logging
from collections import OrderedDict

from aiogram.exceptions import TelegramAPIError
from aiogram.types import InlineKeyboardMarkup, Message

from app.database import store

logger = logging.getLogger("dml_filehub")


class KeyboardTracker:
    def __init__(self, capacity=1024):
        self.capacity = capacity
        self.latest = OrderedDict()
        # Fixed stripes avoid unbounded per-chat lock allocation.
        self.locks = [asyncio.Lock() for _ in range(64)]

    def remember(self, chat_id, message_id):
        self.latest[chat_id] = message_id
        self.latest.move_to_end(chat_id)
        while len(self.latest) > self.capacity:
            self.latest.popitem(last=False)

    async def previous(self, chat_id):
        if chat_id in self.latest:
            return self.latest[chat_id]
        if store.enabled:
            try:
                return await store.call(store.get_keyboard, chat_id)
            except Exception:
                logger.warning("Could not load previous keyboard metadata.")
        return None

    async def reply(self, source, *args, **kwargs):
        chat = getattr(source, "chat", None)
        if chat is None or chat.type != "private":
            return await source.answer(*args, **kwargs)
        chat_id = chat.id
        async with self.locks[chat_id % len(self.locks)]:
            # Send first: a failed new reply must not remove a usable keyboard.
            posted = await source.answer(*args, **kwargs)
            if not isinstance(posted, Message):
                return posted
            previous = await self.previous(chat_id)
            new_id = posted.message_id if isinstance(kwargs.get("reply_markup"), InlineKeyboardMarkup) else None
            old_ids = {previous} if previous is not None else set()
            # Also clear a clicked legacy menu, including after a restart.
            if isinstance(getattr(source, "reply_markup", None), InlineKeyboardMarkup):
                old_ids.add(source.message_id)
            old_ids.discard(posted.message_id)
            for old_id in old_ids:
                try:
                    await source.bot.edit_message_reply_markup(
                        chat_id=chat_id, message_id=old_id, reply_markup=None)
                except TelegramAPIError:
                    # Telegram may reject editing a deleted or already-cleared message.
                    logger.info("Could not clear an obsolete keyboard.")
            self.remember(chat_id, new_id)
            if store.enabled and new_id != previous:
                try:
                    await store.call(store.set_keyboard, chat_id, new_id)
                except Exception:
                    logger.warning("Could not save latest keyboard metadata.")
            return posted


tracker = KeyboardTracker()


async def send_reply(source, *args, **kwargs):
    return await tracker.reply(source, *args, **kwargs)
