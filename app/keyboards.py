"""Replace current navigation screens, append actual results, and clear obsolete buttons."""
import asyncio
import logging
from collections import OrderedDict

from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import InlineKeyboardMarkup, Message
from app.database import store

logger = logging.getLogger("dml_filehub")


class KeyboardTracker:
    def __init__(self, capacity=1024):
        self.capacity = capacity
        self.latest = OrderedDict()
        self.screens = set()
        self.locks = [asyncio.Lock() for _ in range(64)]

    def remember(self, chat_id, message_id, menu_screen=False):
        self.latest[chat_id] = message_id
        self.latest.move_to_end(chat_id)
        if message_id is not None and menu_screen:
            self.screens.add(chat_id)
        else:
            self.screens.discard(chat_id)
        while len(self.latest) > self.capacity:
            expired, _ = self.latest.popitem(last=False)
            self.screens.discard(expired)

    async def previous(self, chat_id):
        if chat_id in self.latest:
            return self.latest[chat_id]
        if store.enabled:
            try:
                message_id, menu_screen = await store.call(store.get_keyboard, chat_id)
                self.remember(chat_id, message_id, menu_screen)
                return message_id
            except Exception:
                logger.warning("Could not load previous keyboard metadata.")
        return None

    async def _fresh(self, source, chat_id, args, kwargs, menu_screen):
        posted = await source.answer(*args, **kwargs)
        if not isinstance(posted, Message):
            return posted
        previous = await self.previous(chat_id)
        new_id = posted.message_id if isinstance(kwargs.get("reply_markup"), InlineKeyboardMarkup) else None
        old_ids = {previous} if previous is not None else set()
        if isinstance(getattr(source, "reply_markup", None), InlineKeyboardMarkup):
            old_ids.add(source.message_id)
        old_ids.discard(posted.message_id)
        for old_id in old_ids:
            try:
                await source.bot.edit_message_reply_markup(
                    chat_id=chat_id, message_id=old_id, reply_markup=None)
            except TelegramAPIError:
                logger.info("Could not clear an obsolete keyboard.")
        is_screen = bool(new_id is not None and menu_screen)
        self.remember(chat_id, new_id, is_screen)
        if store.enabled and new_id != previous:
            try:
                await store.call(store.set_keyboard, chat_id, new_id, is_screen)
            except Exception:
                logger.warning("Could not save latest keyboard metadata.")
        return posted

    async def reply(self, source, *args, menu_screen=False, **kwargs):
        chat = getattr(source, "chat", None)
        if chat is None or chat.type != "private":
            return await source.answer(*args, **kwargs)
        async with self.locks[chat.id % len(self.locks)]:
            # Send first so failed replies never remove existing controls.
            return await self._fresh(source, chat.id, args, kwargs, menu_screen)

    async def navigate(self, source, *args, **kwargs):
        chat = getattr(source, "chat", None)
        if chat is None or chat.type != "private":
            return await source.answer(*args, **kwargs)
        async with self.locks[chat.id % len(self.locks)]:
            previous = await self.previous(chat.id)
            # Only edit a confirmed CURRENT navigation screen, never a result,
            # a confirmation, or an old menu above newer conversation messages.
            if (previous is not None and previous == source.message_id
                    and chat.id in self.screens and getattr(source, "text", None)
                    and isinstance(getattr(source, "reply_markup", None), InlineKeyboardMarkup)):
                try:
                    return await source.edit_text(*args, **kwargs)
                except TelegramBadRequest as exc:
                    if "message is not modified" in str(exc).lower():
                        return source
                    logger.info("Current screen could not be edited; sending a new menu.")
                except TelegramAPIError:
                    logger.info("Current screen could not be edited; sending a new menu.")
            return await self._fresh(source, chat.id, args, kwargs, True)


tracker = KeyboardTracker()


async def send_reply(source, *args, menu_screen=False, **kwargs):
    return await tracker.reply(source, *args, menu_screen=menu_screen, **kwargs)


async def navigate_reply(source, *args, menu_screen=True, **kwargs):
    return await tracker.navigate(source, *args, **kwargs)
