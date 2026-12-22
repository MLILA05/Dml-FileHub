"""Preserve every chat message; collapse previous inline buttons before the next reply."""
import asyncio
import logging
from collections import OrderedDict

from aiogram.exceptions import TelegramAPIError
from aiogram.types import InlineKeyboardMarkup, Message
from app.database import store

logger = logging.getLogger("dml_filehub")
BUTTON_TRANSITION_SECONDS = 0.2


class KeyboardTracker:
    def __init__(self, capacity=1024):
        self.capacity = capacity
        self.latest = OrderedDict()
        self.markups = {}
        self.locks = [asyncio.Lock() for _ in range(64)]

    def remember(self, chat_id, message_id, markup=None):
        self.latest[chat_id] = message_id
        self.latest.move_to_end(chat_id)
        if message_id is not None and isinstance(markup, InlineKeyboardMarkup):
            self.markups[chat_id] = markup
        else:
            self.markups.pop(chat_id, None)
        while len(self.latest) > self.capacity:
            expired, _ = self.latest.popitem(last=False)
            self.markups.pop(expired, None)

    async def previous(self, chat_id):
        if chat_id in self.latest:
            return self.latest[chat_id]
        if store.enabled:
            try:
                message_id = await store.call(store.get_keyboard, chat_id)
                self.remember(chat_id, message_id)
                return message_id
            except Exception:
                logger.warning("Could not load previous keyboard metadata.")
        return None

    async def change_markup(self, source, chat_id, message_id, markup):
        try:
            await source.bot.edit_message_reply_markup(
                chat_id=chat_id, message_id=message_id, reply_markup=markup)
            return True
        except TelegramAPIError:
            logger.info("Telegram did not accept a keyboard update.")
            return False

    async def reply(self, source, *args, **kwargs):
        chat = getattr(source, "chat", None)
        if chat is None or chat.type != "private":
            return await source.answer(*args, **kwargs)
        chat_id = chat.id
        async with self.locks[chat_id % len(self.locks)]:
            previous = await self.previous(chat_id)
            known = {}
            if previous is not None and chat_id in self.markups:
                known[previous] = self.markups[chat_id]
            clicked = getattr(source, "reply_markup", None)
            if isinstance(clicked, InlineKeyboardMarkup):
                known[source.message_id] = clicked

            # Change only reply markup, not message text or message existence.
            # Known buttons can be restored if sending the next reply fails.
            cleared = {}
            for old_id, markup in known.items():
                if await self.change_markup(source, chat_id, old_id, None):
                    cleared[old_id] = markup
            try:
                if cleared:
                    # Give Telegram a short interval to deliver the native
                    # keyboard-collapse update before the new message arrives.
                    await asyncio.sleep(BUTTON_TRANSITION_SECONDS)
                posted = await source.answer(*args, **kwargs)
            except (Exception, asyncio.CancelledError):
                for old_id, markup in cleared.items():
                    await self.change_markup(source, chat_id, old_id, markup)
                raise
            if not isinstance(posted, Message):
                return posted

            # A persisted ID after restart may have no in-memory markup to
            # restore. Clear it after delivery rather than risk losing controls.
            if previous is not None and previous not in known and previous != posted.message_id:
                await self.change_markup(source, chat_id, previous, None)
            new_markup = kwargs.get("reply_markup")
            new_id = posted.message_id if isinstance(new_markup, InlineKeyboardMarkup) else None
            self.remember(chat_id, new_id, new_markup)
            if store.enabled and new_id != previous:
                try:
                    await store.call(store.set_keyboard, chat_id, new_id)
                except Exception:
                    logger.warning("Could not save latest keyboard metadata.")
            return posted


tracker = KeyboardTracker()


async def send_reply(source, *args, **kwargs):
    return await tracker.reply(source, *args, **kwargs)
