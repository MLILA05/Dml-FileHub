"""Acknowledge Telegram callbacks without executing expired button actions."""
import logging
from aiogram.exceptions import TelegramBadRequest

logger = logging.getLogger("dml_filehub")


async def acknowledge(callback, *args, **kwargs) -> bool:
    try:
        await callback.answer(*args, **kwargs)
        return True
    except TelegramBadRequest as exc:
        description = str(exc).lower()
        if ("query is too old" in description or
                "query id is invalid" in description or
                "query_id_invalid" in description):
            logger.info("Ignored expired Telegram button callback.")
            return False
        raise
