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
from app.database import store
from app.callbacks import acknowledge
from app.admin import router as admin_router, AccessMiddleware, is_admin
from app.sessions import FileRef, Session, SessionStore
from app.processing import ProcessingError, sniff, pdf_merge, pdf_rotate, pdf_split, image_convert, pdf_extract_text, file_details, safe_filename, pdf_compress, pdf_to_docx, pdf_to_images

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("dml_filehub")
router = Router()
router.message.filter(F.chat.type == "private")
dispatcher = Dispatcher()
dispatcher.message.outer_middleware(AccessMiddleware())
dispatcher.callback_query.outer_middleware(AccessMiddleware())
dispatcher.include_router(admin_router)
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
        [("Compress PDF", "compress"), ("PDF → Word (text)", "docx"), ("Split PDF", "split"), ("Merge PDFs", "merge"), ("Extract text", "text"), ("PDF → Images", "images"), ("Rotate 90°", "rotate"), ("Rename", "rename")]
        if kind == "pdf" else
        [("To JPG", "jpg"), ("To PNG", "png"), ("To WebP", "webp"), ("To PDF", "pdf"), ("Rename", "rename")]
    )
    for text, action in options:
        kb.button(text=text, callback_data=f"tool:{nonce}:{action}")
    kb.button(text="✖ Cancel", callback_data=f"tool:{nonce}:cancel")
    kb.adjust(2)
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
    "pdf": "📄 PDF tools\n\n• Compress PDF (lossless)\n• PDF to Word (selectable text only)\n• PDF to images (up to 10 pages)\n• Rename\n• Merge PDFs\n• Rotate 90°\n• Split pages (up to 10)\n• Extract selectable text\n\nSend a PDF to choose an operation.",
    "image": "🖼 Image tools\n\n• Convert to JPG, PNG or WebP\n• Convert image to PDF\n• Rename\n\nSend an image to choose an operation.",
    "document": "📝 Document tools\n\nConvert selectable PDF text to an editable Word document. Original page layout and images are not preserved. Send a PDF and choose PDF → Word (text).",
    "extract": "🔎 Extract selectable text from PDF. Send a PDF and choose Extract text. Scanned files need OCR (not yet available).",
    "about": "ℹ️ Dml FileHub — smart Telegram file assistant, alpha. PDF and image tools run on the owner's VPS. No website required.",
    "help": "Send a PDF or image as a document (or a Telegram photo). Choose an action from the buttons. For PDF merge, send more PDFs (up to 5 total), then tap Finish Merge.",
    "privacy": "🔒 Telegram user ID, activity time and job outcomes are recorded when the admin database is enabled. No file content or filenames are stored in the database. Temporary Telegram file references expire for use after five minutes of inactivity. File content is downloaded for validation and conversion, not stored in session history. Telegram may retain copies under its own policies. Do not upload highly sensitive files to a service you have not independently assessed.",
}


def home_menu():
    kb = InlineKeyboardBuilder()
    for label, action in (
        ("📎 Upload a file", "upload"),
        ("📄 PDF tools", "pdf"),
        ("🖼 Image tools", "image"),
        ("📝 Document tools", "document"),
        ("🔎 Extract text", "extract"),
        ("👤 My account", "account"),
        ("ℹ️ About", "about"),
        ("❓ Help", "help"),
        ("🔒 Privacy", "privacy"),
        ("✖ Cancel operation", "cancel"),
    ):
        kb.button(text=label, callback_data=f"home:{action}")
    kb.adjust(1, 2, 2, 2, 2, 1)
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
                BotCommand(command="subscribe", description="Opt in to announcements"),
                BotCommand(command="unsubscribe", description="Opt out of announcements"),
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
        await acknowledge(callback, "Use a private chat with the bot.", show_alert=True)
        return
    action = (callback.data or "").partition(":")[2]
    if action not in HOME_TEXT and action not in {"menu", "again", "cancel", "account"}:
        await acknowledge(callback, "Option unavailable.", show_alert=True)
        return
    if not await acknowledge(callback):
        return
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
    elif action == "account":
        try:
            if not store.enabled:
                info = "Account statistics are not configured."
            else:
                usage = await store.call(store.user_usage, callback.from_user.id)
                limit = "Unlimited (owner)" if is_admin(callback.from_user.id) else str(usage["limit"])
                info = f"My account\nTelegram ID: {callback.from_user.id}\nQuota used today (UTC): {usage['today']} / {limit}\nSuccessful jobs: {usage['successful']}\nAnnouncements: /subscribe or /unsubscribe"
            await callback.message.answer(info, reply_markup=back_menu())
        except Exception:
            await callback.message.answer("Account statistics unavailable.", reply_markup=back_menu())
    elif action == "again":
        uploads.remove(callback.from_user.id)
        await callback.message.answer(HOME_TEXT["upload"], reply_markup=back_menu())
    else:
        await callback.message.answer(HOME_TEXT[action], reply_markup=back_menu())


async def quota_allowed(uid: int) -> bool:
    if not store.enabled or is_admin(uid):
        return True
    try:
        return await store.call(store.reserve, uid)
    except Exception:
        logger.warning("Usage quota could not be checked.")
        return False


async def record_job(job_id, uid, action, success, inputs=1):
    if store.enabled:
        try:
            await store.call(store.record, job_id, uid, action, success, inputs)
        except Exception:
            logger.warning("Job metrics could not be saved.")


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
        async with sem:
            kind, fmt, details = await run_conversion(file_details, raw)
        ext = "jpg" if fmt == "JPEG" else fmt.lower()
        filename = safe_filename(getattr(tgfile, "file_name", None) or "photo", ext)
        ref = FileRef(tgfile.file_id, len(raw), kind, filename)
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
        await message.answer(
            f"✅ File received successfully!\n\nFilename: {filename}\nFormat: {fmt}\n"
            f"Size: {ref.size / 1024 / 1024:.2f} MB\n{details}\n\nSelect an operation:",
            reply_markup=menu(ref.kind, state.nonce),
        )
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
        await acknowledge(callback, "Use a private chat with the bot.", show_alert=True)
        return
    uid = callback.from_user.id
    state = uploads.get(uid)
    parts = (callback.data or "").split(":")
    if len(parts) != 3 or not state or not secrets.compare_digest(parts[1], state.nonce):
        await acknowledge(callback, "This file session expired. Upload your file again.", show_alert=True)
        return
    action = parts[2]
    if action == "cancel":
        if not await acknowledge(callback, "Cancelled."):
            return
        if uploads.get(uid) is not state:
            return
        uploads.remove(uid, state)
        await retire_tool_menu(callback.message)
        await callback.message.answer("Current operation cancelled.", reply_markup=home_menu())
        return
    if action == "rename":
        if state.waiting or state.renaming:
            await acknowledge(callback, "Complete or cancel the pending operation first.", show_alert=True)
            return
        if not await acknowledge(callback):
            return
        if uploads.get(uid) is not state or state.waiting or state.renaming:
            return
        state.renaming = True
        state.touch()
        await retire_tool_menu(callback.message)
        await callback.message.answer("Enter a new filename (without its extension), or /cancel.")
        return
    if action == "merge":
        if state.source.kind != "pdf" or state.waiting or state.renaming:
            await acknowledge(callback, "Merge already started or PDF required.", show_alert=True)
            return
        if not await acknowledge(callback):
            return
        if uploads.get(uid) is not state or state.waiting or state.renaming:
            return
        state.merge = [state.source]
        state.waiting = True
        state.touch()
        await retire_tool_menu(callback.message)
        await callback.message.answer("Send the next PDF (up to 5 total), then tap Finish Merge.", reply_markup=merge_menu(state.nonce))
        return
    if action == "finish" and (not state.waiting or len(state.merge) < 2):
        await acknowledge(callback, "Send at least one more PDF.", show_alert=True)
        return
    valid_actions = {"rotate", "split", "text", "finish", "compress", "docx", "images"} if state.source.kind == "pdf" else {"jpg", "png", "webp", "pdf"}
    if action not in valid_actions or state.renaming or (state.waiting and action != "finish"):
        await acknowledge(callback, "Operation unavailable.", show_alert=True)
        return
    if sem.locked():
        await acknowledge(callback, "The service is busy. Please retry shortly.", show_alert=True)
        return
    # Acquire before first await so a duplicate callback cannot start another job.
    await sem.acquire()
    started = success = False
    try:
        if not await acknowledge(callback, "Checking operation…"):
            return
        if uploads.get(uid) is not state:
            await callback.message.answer("File session expired. Send your file again.")
            return
        if not await quota_allowed(uid):
            await callback.message.answer("Daily usage limit reached or quota unavailable.")
            return
        if uploads.get(uid) is not state:
            await callback.message.answer("File session expired. Send your file again.")
            return
        uploads.remove(uid, state)
        started = True
        await retire_tool_menu(callback.message)
        await callback.message.answer("⏳ Processing your file…")
        source_size = sum(ref.size for ref in state.merge) if action == "finish" else state.source.size
        output_size = 0
        if action == "finish":
            chunks = [await _read_ref(ref) for ref in state.merge]
            result = await run_conversion(pdf_merge, chunks)
            output_size = len(result)
            await _deliver(callback.message, result, "merged.pdf")
        else:
            raw = await _read_ref(state.source)
            if action in {"compress", "docx", "images"}:
                if action == "images":
                    pages = await run_conversion(pdf_to_images, raw)
                    output_size = sum(map(len, pages))
                    for i, page in enumerate(pages, 1):
                        await _deliver(callback.message, page, f"page_{i}.png")
                else:
                    result = await run_conversion(pdf_compress if action == "compress" else pdf_to_docx, raw)
                    output_size = len(result)
                    filename = "compressed.pdf" if action == "compress" else "extracted_text.docx"
                    await _deliver(callback.message, result, filename)
            elif action == "rotate":
                result = await run_conversion(pdf_rotate, raw)
                output_size = len(result)
                await _deliver(callback.message, result, "rotated.pdf")
            elif action == "text":
                result = await run_conversion(pdf_extract_text, raw)
                output_size = len(result)
                await _deliver(callback.message, result, "extracted.txt")
            elif action == "split":
                pages = await run_conversion(pdf_split, raw)
                output_size = sum(map(len, pages))
                for i, page in enumerate(pages, 1):
                    await _deliver(callback.message, page, f"page_{i}.pdf")
            else:
                result, ext = await run_conversion(image_convert, raw, action)
                output_size = len(result)
                await _deliver(callback.message, result, f"converted.{ext}")
        success = True
        await callback.message.answer(conversion_summary(source_size, output_size, action), reply_markup=result_menu())
    except ProcessingError as exc:
        await callback.message.answer(f"⚠️ {exc}", reply_markup=result_menu())
    except asyncio.TimeoutError:
        await callback.message.answer("⚠️ Processing timed out. Try a smaller file.", reply_markup=result_menu())
    except Exception:
        logger.warning("Processing failed")
        await callback.message.answer("⚠️ Processing failed. Try a smaller or different file.", reply_markup=result_menu())
    finally:
        sem.release()
        if started:
            await record_job(state.nonce, uid, action, success, len(state.merge) if action == "finish" else 1)

def conversion_summary(source_size: int, output_size: int, action: str) -> str:
    summary = (f"✅ Conversion complete! Your file is ready.\n\n"
               f"Original size: {source_size / 1024 / 1024:.2f} MB\n"
               f"Output size: {output_size / 1024 / 1024:.2f} MB")
    if action == "compress" and source_size:
        saved = max(0, (source_size - output_size) / source_size * 100)
        summary += f"\nSpace saved: {saved:.1f}%"
        if saved == 0:
            summary += " (already optimized)"
    return summary + "\n\nWhat would you like to do next?"


@router.message(F.text)
async def rename_file(message: Message):
    if not message.from_user:
        return
    uid = message.from_user.id
    state = uploads.get(uid)
    if not state or not state.renaming:
        return
    name = (message.text or "").strip()
    if not name or name.startswith("/") or len(name) > 80:
        await message.answer("Enter a filename of 1–80 characters, or /cancel.")
        return
    if sem.locked():
        await message.answer("The service is busy. Please retry shortly.")
        return
    await sem.acquire()
    started = success = False
    try:
        if not await quota_allowed(uid):
            await message.answer("Daily usage limit reached or quota unavailable.")
            return
        if uploads.get(uid) is not state:
            await message.answer("File session expired.")
            return
        uploads.remove(uid, state)
        started = True
        raw = await _read_ref(state.source)
        ext = state.source.name.rsplit(".", 1)[-1]
        filename = safe_filename(name + "." + ext, ext)
        await _deliver(message, raw, filename)
        success = True
        await message.answer(f"✅ File renamed to {filename}.", reply_markup=result_menu())
    except ProcessingError as exc:
        await message.answer(f"⚠️ {exc}", reply_markup=result_menu())
    except Exception:
        logger.warning("Rename failed")
        await message.answer("Could not rename the file.", reply_markup=result_menu())
    finally:
        sem.release()
        if started:
            await record_job(state.nonce, uid, "rename", success)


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
        if settings.mongodb_uri:
            await store.call(store.connect, settings.mongodb_uri, settings.mongodb_database)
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
        await store.call(store.close)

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
