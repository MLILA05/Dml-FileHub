"""Webhook-based Telegram file assistant; small alpha suitable for iterative development."""
import asyncio
import io
import logging
import secrets
import time
from contextlib import asynccontextmanager
from typing import Optional

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command
from aiogram.exceptions import TelegramAPIError
from aiogram.types import BotCommand, BotCommandScopeAllPrivateChats, CallbackQuery, Message, Update, BufferedInputFile
from aiogram.utils.keyboard import InlineKeyboardBuilder
from fastapi import FastAPI, HTTPException, Request

from app.config import settings
from app.sessions import FileRef, Session, SessionStore
from app.processing import ProcessingError, sniff, pdf_merge, pdf_rotate, pdf_split, image_convert, pdf_extract_text

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("dml_filehub")
router = Router()
router.message.filter(F.chat.type == "private")
dispatcher = Dispatcher()
dispatcher.include_router(router)
bot: Optional[Bot] = None
MAX_BYTES = settings.max_file_size_mb * 1024 * 1024
sem = asyncio.Semaphore(max(1, settings.max_concurrent_jobs))

# Raw files are downloaded only for signature checks and processing, not retained in sessions.
uploads = SessionStore()
download_lock = asyncio.Lock()

class BoundedBuffer(io.BytesIO):
    def write(self, data):
        if self.tell() + len(data) > MAX_BYTES:
            raise ProcessingError("File exceeds this bot's upload limit.")
        return super().write(data)

def menu(kind: str, nonce: str):
    kb = InlineKeyboardBuilder()
    options = (
        [("Merge PDFs", "merge"), ("Rotate 90°", "rotate"), ("Split pages", "split"), ("Extract text", "text")]
        if kind == "pdf" else
        [("To JPG", "jpg"), ("To PNG", "png"), ("To WebP", "webp"), ("To PDF", "pdf")]
    )
    for text, action in options:
        kb.button(text=text, callback_data=f"tool:{nonce}:{action}")
    kb.button(text="✖ Cancel", callback_data=f"tool:{nonce}:cancel")
    kb.adjust(2, 2, 1)
    return kb.as_markup()

def merge_menu(nonce: str):
    kb = InlineKeyboardBuilder()
    kb.button(text="Finish Merge", callback_data=f"tool:{nonce}:finish")
    kb.button(text="Cancel", callback_data=f"tool:{nonce}:cancel")
    kb.adjust(2)
    return kb.as_markup()

WELCOME_TEXT = (
    "👋 Welcome to Dml FileHub!\n\n"
    "Convert and manage your PDFs and images right here in Telegram.\n\n"
    "Choose a tool below or send a file to get started."
)

HOME_TEXT = {
    "upload": "📎 Send a PDF, JPG, PNG or WebP using Telegram's paperclip or attachment menu. I'll detect the format and show the available actions.",
    "pdf": "📄 PDF tools\n\n• Merge PDFs\n• Rotate 90°\n• Split pages (up to 10)\n• Extract selectable text\n\nSend a PDF to choose an operation.",
    "image": "🖼 Image tools\n\n• Convert to JPG, PNG or WebP\n• Convert image to PDF\n\nSend an image to choose an operation.",
    "help": "Send a PDF or image as a document (or a Telegram photo). Choose an action from the buttons. For PDF merge, send more PDFs (up to 5 total), then tap Finish Merge.",
    "privacy": "🔒 Temporary Telegram file references expire for use after five minutes of inactivity. File content is downloaded for validation and conversion, not stored in session history. Telegram may retain copies under its own policies. Do not upload highly sensitive files to a service you have not independently assessed.",
}


def home_menu():
    kb = InlineKeyboardBuilder()
    for label, action in (
        ("📎 Upload a file", "upload"),
        ("📄 PDF tools", "pdf"),
        ("🖼 Image tools", "image"),
        ("❓ Help", "help"),
        ("🔒 Privacy", "privacy"),
        ("✖ Cancel operation", "cancel"),
    ):
        kb.button(text=label, callback_data=f"home:{action}")
    kb.adjust(1, 2, 2, 1)
    return kb.as_markup()


def back_menu():
    kb = InlineKeyboardBuilder()
    kb.button(text="⬅ Main menu", callback_data="home:menu")
    return kb.as_markup()


def result_menu():
    kb = InlineKeyboardBuilder()
    kb.button(text="📎 Send again", callback_data="home:again")
    kb.button(text="🏠 Main menu", callback_data="home:menu")
    kb.button(text="✖ Cancel", callback_data="home:cancel")
    kb.adjust(2, 1)
    return kb.as_markup()


async def retire_tool_menu(message: Message):
    # Remove consumed action buttons without changing the original message text.
    try:
        await message.edit_reply_markup(reply_markup=None)
    except TelegramAPIError:
        logger.info("Could not clear an old tool keyboard.")


async def register_commands(active_bot: Bot):
    try:
        await active_bot.set_my_commands(
            [
                BotCommand(command="start", description="Open Dml FileHub"),
                BotCommand(command="menu", description="Main menu"),
                BotCommand(command="tools", description="Browse file tools"),
                BotCommand(command="help", description="How to use the bot"),
                BotCommand(command="privacy", description="File privacy"),
                BotCommand(command="cancel", description="Cancel pending operation"),
            ],
            scope=BotCommandScopeAllPrivateChats(),
        )
    except TelegramAPIError:
        logger.warning("Could not register the Telegram command menu.")


@router.message(Command("start", "menu"))
async def start(message: Message):
    await message.answer(WELCOME_TEXT, reply_markup=home_menu())


@router.message(Command("tools"))
async def tools(message: Message):
    await message.answer("Choose a file tool:", reply_markup=home_menu())


@router.message(Command("help"))
async def help_command(message: Message):
    await message.answer(HOME_TEXT["help"], reply_markup=back_menu())


@router.message(Command("privacy"))
async def privacy(message: Message):
    await message.answer(HOME_TEXT["privacy"], reply_markup=back_menu())


@router.message(Command("cancel"))
async def cancel(message: Message):
    pending = message.from_user and uploads.get(message.from_user.id)
    if pending:
        uploads.remove(message.from_user.id, pending)
    await message.answer(
        "Current operation cancelled." if pending else "No pending operation to cancel.",
        reply_markup=home_menu(),
    )


@router.callback_query(F.data.startswith("home:"))
async def navigate_home(callback: CallbackQuery):
    if not callback.from_user or not isinstance(callback.message, Message) or callback.message.chat.type != "private" or callback.message.chat.id != callback.from_user.id:
        await callback.answer("Use a private chat with the bot.", show_alert=True)
        return
    action = (callback.data or "").partition(":")[2]
    if action not in HOME_TEXT and action not in {"menu", "again", "cancel"}:
        await callback.answer("Option unavailable.", show_alert=True)
        return
    await callback.answer()
    # Send a new reply so navigation stays near the latest messages.
    if action == "menu":
        await callback.message.answer(WELCOME_TEXT, reply_markup=home_menu())
    elif action == "cancel":
        pending = uploads.get(callback.from_user.id)
        if pending:
            uploads.remove(callback.from_user.id, pending)
        await callback.message.answer(
            "Current operation cancelled." if pending else "No pending operation to cancel.",
            reply_markup=home_menu(),
        )
    elif action == "again":
        uploads.remove(callback.from_user.id)
        await callback.message.answer(HOME_TEXT["upload"], reply_markup=back_menu())
    else:
        await callback.message.answer(HOME_TEXT[action], reply_markup=back_menu())


async def _download(file_id: str, reported: int = 0) -> bytes:
    if bot is None:
        raise ProcessingError("Bot is not configured.")
    if reported > MAX_BYTES:
        raise ProcessingError("File exceeds this bot's upload limit.")
    async with download_lock:
        file = await bot.get_file(file_id)
        if file.file_size and file.file_size > MAX_BYTES:
            raise ProcessingError("File exceeds this bot's upload limit.")
        with BoundedBuffer() as buf:
            await bot.download(file, destination=buf)
            return buf.getvalue()

async def _read_ref(ref: FileRef) -> bytes:
    raw = await _download(ref.file_id, ref.size)
    if sniff(raw) != ref.kind or len(raw) != ref.size:
        raise ProcessingError("The uploaded file changed. Please send it again.")
    return raw

@router.message(F.document | F.photo)
async def new_file(message: Message):
    if not message.from_user:
        return
    uid = message.from_user.id
    if sem.locked():
        await message.answer("The service is busy. Please retry shortly.")
        return
    try:
        tgfile = message.document or message.photo[-1]
        raw = await _download(tgfile.file_id, tgfile.file_size or 0)
        ref = FileRef(tgfile.file_id, len(raw), sniff(raw))
        del raw
        prior = uploads.get(uid)
        if prior and prior.waiting:
            if ref.kind != "pdf":
                raise ProcessingError("Send a PDF to add it to the merge.")
            if len(prior.merge) >= 5:
                raise ProcessingError("You can merge up to 5 PDFs.")
            if sum(x.size for x in prior.merge) + ref.size > MAX_BYTES:
                raise ProcessingError("Combined PDF inputs exceed the upload limit.")
            prior.merge.append(ref)
            prior.touch()
            await message.answer(f"PDF {len(prior.merge)} added. Send another PDF or tap Finish Merge.", reply_markup=merge_menu(prior.nonce))
            return
        state = Session(ref)
        uploads.put(uid, state)
        await message.answer(f"✅ {ref.kind.upper()} detected ({ref.size/1024/1024:.2f} MB). Choose an operation:", reply_markup=menu(ref.kind, state.nonce))
    except ProcessingError as exc:
        await message.answer(f"⚠️ {exc}")
    except Exception:
        logger.warning("File handling failed")
        await message.answer("⚠️ Could not download this file. Please try a smaller file.")

async def _deliver(message: Message, content: bytes, filename: str):
    if len(content) > 45 * 1024 * 1024:
        raise ProcessingError("Output is too large to send through this bot.")
    if not content:
        raise ProcessingError("The output was empty.")
    await message.answer_document(BufferedInputFile(content, filename=filename))

@router.callback_query(F.data.startswith("tool:"))
async def handle_tool(callback: CallbackQuery):
    if not callback.from_user or not isinstance(callback.message, Message) or callback.message.chat.type != "private" or callback.message.chat.id != callback.from_user.id:
        await callback.answer("Use a private chat with the bot.", show_alert=True)
        return
    uid = callback.from_user.id
    state = uploads.get(uid)
    parts = (callback.data or "").split(":")
    if len(parts) != 3 or not state or not secrets.compare_digest(parts[1], state.nonce):
        await callback.answer("This file session expired. Upload your file again.", show_alert=True)
        return
    action = parts[2]
    if action == "cancel":
        uploads.remove(uid, state)
        await callback.answer("Cancelled.")
        await retire_tool_menu(callback.message)
        await callback.message.answer("Current operation cancelled.", reply_markup=home_menu())
        return
    if action == "merge":
        if state.source.kind != "pdf" or state.waiting:
            await callback.answer("Merge already started or PDF required.", show_alert=True)
            return
        state.merge = [state.source]
        state.waiting = True
        state.touch()
        await callback.answer()
        await retire_tool_menu(callback.message)
        await callback.message.answer("Send the next PDF (up to 5 total), then tap Finish Merge.", reply_markup=merge_menu(state.nonce))
        return
    if action == "finish" and (not state.waiting or len(state.merge) < 2):
        await callback.answer("Send at least one more PDF.", show_alert=True)
        return
    valid_actions = {"rotate", "split", "text", "finish"} if state.source.kind == "pdf" else {"jpg", "png", "webp", "pdf"}
    if action not in valid_actions or (state.waiting and action != "finish"):
        await callback.answer("Operation unavailable.", show_alert=True)
        return
    if sem.locked():
        await callback.answer("The service is busy. Please retry shortly.", show_alert=True)
        return
    # Acquire before first await so a duplicate callback cannot start another job.
    await sem.acquire()
    uploads.remove(uid, state)
    try:
        await callback.answer("Processing...")
        await retire_tool_menu(callback.message)
        if action == "finish":
            chunks = [await _read_ref(ref) for ref in state.merge]
            result = await run_conversion(pdf_merge, chunks)
            await _deliver(callback.message, result, "merged.pdf")
        else:
            raw = await _read_ref(state.source)
            if action == "rotate":
                result = await run_conversion(pdf_rotate, raw)
                await _deliver(callback.message, result, "rotated.pdf")
            elif action == "text":
                result = await run_conversion(pdf_extract_text, raw)
                await _deliver(callback.message, result, "extracted.txt")
            elif action == "split":
                pages = await run_conversion(pdf_split, raw)
                for i, page in enumerate(pages, 1):
                    await _deliver(callback.message, page, f"page_{i}.pdf")
            else:
                result, ext = await run_conversion(image_convert, raw, action)
                await _deliver(callback.message, result, f"converted.{ext}")
        await callback.message.answer("✅ Conversion complete! Your file is ready.\n\nWhat would you like to do next?", reply_markup=result_menu())
    except ProcessingError as exc:
        await callback.message.answer(f"⚠️ {exc}", reply_markup=result_menu())
    except asyncio.TimeoutError:
        await callback.message.answer("⚠️ Processing timed out. Try a smaller file.", reply_markup=result_menu())
    except Exception:
        logger.warning("Processing failed")
        await callback.message.answer("⚠️ Processing failed. Try a smaller or different file.", reply_markup=result_menu())
    finally:
        sem.release()

async def run_conversion(fn, *args):
    # A thread cannot be forcibly stopped: after a timeout, hold capacity until it exits.
    task = asyncio.create_task(asyncio.to_thread(fn, *args))
    try:
        return await asyncio.wait_for(asyncio.shield(task), timeout=settings.processing_timeout_seconds)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        try:
            await task
        except Exception:
            pass
        raise

@asynccontextmanager
async def lifespan(app: FastAPI):
    global bot
    polling_task = None
    app.state.polling_task = None
    if settings.bot_mode not in {"webhook", "polling"}:
        raise ValueError("BOT_MODE must be webhook or polling.")
    if settings.bot_mode == "polling" and not settings.bot_token:
        raise ValueError("BOT_TOKEN is required in polling mode.")
    try:
        if settings.bot_token:
            bot = Bot(token=settings.bot_token)
            if settings.bot_mode == "polling":
                # Only one transport per token; preserve unprocessed updates.
                await bot.get_me()
                await bot.delete_webhook(drop_pending_updates=False)
                await register_commands(bot)
                polling_task = asyncio.create_task(dispatcher.start_polling(
                    bot, handle_signals=False, close_bot_session=False,
                    handle_as_tasks=False, allowed_updates=dispatcher.resolve_used_update_types(),
                ))
                app.state.polling_task = polling_task
            elif settings.webhook_base_url and settings.webhook_secret:
                await bot.set_webhook(settings.webhook_base_url + "/telegram/webhook", secret_token=settings.webhook_secret, allowed_updates=dispatcher.resolve_used_update_types())
                await register_commands(bot)
        else:
            logger.warning("BOT_TOKEN missing: health endpoint available, Telegram bot disabled.")
        yield
    finally:
        if polling_task is not None:
            if not polling_task.done():
                try:
                    await dispatcher.stop_polling()
                except RuntimeError:
                    polling_task.cancel()
            try:
                await polling_task
            except asyncio.CancelledError:
                pass
            except Exception:
                logger.error("Telegram polling stopped unexpectedly.")
        app.state.polling_task = None
        uploads.clear()
        if bot:
            await bot.session.close()
            bot = None

app = FastAPI(title="Dml FileHub", lifespan=lifespan)

@app.get("/health")
async def health(request: Request):
    if settings.bot_mode == "polling":
        task = getattr(request.app.state, "polling_task", None)
        if task is None or task.done():
            raise HTTPException(503, "Telegram polling is not running.")
        return {"status": "ok", "service": "Dml FileHub", "stage": "alpha", "mode": "polling"}
    return {"status": "ok", "service": "Dml FileHub", "stage": "alpha"}

@app.post("/telegram/webhook")
async def webhook(request: Request):
    if settings.bot_mode != "webhook" or not settings.bot_token or not settings.webhook_secret or bot is None:
        raise HTTPException(503, "Telegram bot is not configured.")
    supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not secrets.compare_digest(supplied, settings.webhook_secret):
        raise HTTPException(403, "Unauthorized.")
    try:
        payload = await request.json()
        update = Update.model_validate(payload, context={"bot": bot})
    except (ValueError, TypeError):
        raise HTTPException(400, "Invalid update.")
    await dispatcher.feed_update(bot, update)
    return {"ok": True}
