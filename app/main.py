"""Webhook-based Telegram file assistant; small alpha suitable for iterative development."""
import asyncio
import io
import logging
import secrets
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Optional

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message, Update, BufferedInputFile
from aiogram.utils.keyboard import InlineKeyboardBuilder
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app.config import settings
from app.processing import ProcessingError, sniff, pdf_merge, pdf_rotate, pdf_split, image_convert

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("dml_filehub")
router = Router()
dispatcher = Dispatcher()
dispatcher.include_router(router)
bot: Optional[Bot] = None
MAX_BYTES = settings.max_file_size_mb * 1024 * 1024
sem = asyncio.Semaphore(max(1, settings.max_concurrent_jobs))

@dataclass
class Upload:
    raw: bytes
    kind: str
    created_at: float = field(default_factory=time.monotonic)
    merge: list[bytes] = field(default_factory=list)
    waiting_for_more: bool = False

# Short-lived ephemeral state; replace with a durable session store in Phase 2.
uploads: dict[int, Upload] = {}
ACTIVE_TTL = 300

def menu(kind: str):
    kb = InlineKeyboardBuilder()
    options = (
        [("Merge PDFs", "merge"), ("Rotate 90°", "rotate"), ("Split pages", "split")]
        if kind == "pdf" else
        [("To JPG", "jpg"), ("To PNG", "png"), ("To WebP", "webp"), ("To PDF", "pdf")]
    )
    for text, action in options:
        kb.button(text=text, callback_data=f"tool:{action}")
    kb.adjust(2)
    return kb.as_markup()

def merge_menu():
    kb = InlineKeyboardBuilder()
    kb.button(text="Finish Merge", callback_data="tool:finish")
    kb.button(text="Cancel", callback_data="tool:cancel")
    kb.adjust(2)
    return kb.as_markup()

@router.message(Command("start"))
async def start(message: Message):
    await message.answer("👋 Welcome to Dml FileHub!\n\nSend a PDF, JPG, PNG or WebP file. I'll show you the available actions.\n\nCommands: /tools /help /privacy /cancel")

@router.message(Command("tools"))
async def tools(message: Message):
    await message.answer("📄 PDF: merge, rotate, split (up to 10 pages).\n🖼 Images: convert to JPG, PNG, WebP or PDF.\n\nOther tools are planned, not yet available.")

@router.message(Command("help"))
async def help_command(message: Message):
    await message.answer("Send a PDF or image as a document (or a Telegram photo). Choose an action from the buttons. For PDF merge, send more PDFs (up to 5 total), then tap Finish Merge.")

@router.message(Command("privacy"))
async def privacy(message: Message):
    await message.answer("🔒 We process files temporarily and discard them after processing or timeout. Telegram may retain copies under its own policies. Do not upload highly sensitive files to a service you have not independently assessed.")

@router.message(Command("cancel"))
async def cancel(message: Message):
    if message.from_user:
        uploads.pop(message.from_user.id, None)
    await message.answer("Current operation cancelled.")

async def _download_file(message: Message) -> tuple[bytes, str]:
    if bot is None:
        raise ProcessingError("Bot is not configured.")
    tgfile = message.document or message.photo[-1] if (message.document or message.photo) else None
    if tgfile is None:
        raise ProcessingError("Please send a file.")
    reported = tgfile.file_size or 0
    if reported > MAX_BYTES:
        raise ProcessingError("File exceeds this bot's upload limit.")
    file = await bot.get_file(tgfile.file_id)
    if file.file_size and file.file_size > MAX_BYTES:
        raise ProcessingError("File exceeds this bot's upload limit.")
    buf = io.BytesIO()
    await bot.download(file, destination=buf)
    raw = buf.getvalue()
    if len(raw) > MAX_BYTES:
        raise ProcessingError("File exceeds this bot's upload limit.")
    return raw, sniff(raw)

@router.message(F.document | F.photo)
async def new_file(message: Message):
    if message.chat.type != "private" or not message.from_user:
        return
    uid = message.from_user.id
    try:
        raw, kind = await _download_file(message)
        prior = uploads.get(uid)
        if prior and time.monotonic() - prior.created_at > ACTIVE_TTL:
            prior = None
            uploads.pop(uid, None)
        if prior and prior.waiting_for_more:
            if kind != "pdf":
                raise ProcessingError("Send a PDF to add it to the merge.")
            if len(prior.merge) >= 5:
                raise ProcessingError("You can merge up to 5 PDFs.")
            prior.merge.append(raw)
            prior.created_at = time.monotonic()
            await message.answer(f"PDF {len(prior.merge)} added. Send another PDF or tap Finish Merge.", reply_markup=merge_menu())
            return
        uploads[uid] = Upload(raw=raw, kind=kind)
        await message.answer(f"✅ {kind.upper()} detected ({len(raw)/1024/1024:.2f} MB). Choose an operation:", reply_markup=menu(kind))
    except ProcessingError as exc:
        await message.answer(f"⚠️ {exc}")
    except Exception:
        logger.exception("File handling failed (no file content logged)")
        await message.answer("⚠️ Could not download this file. Please try a smaller file.")

async def _deliver(message: Message, content: bytes, filename: str):
    if len(content) > 45 * 1024 * 1024:
        raise ProcessingError("Output is too large to send through this bot.")
    if not content:
        raise ProcessingError("The output was empty.")
    await message.answer_document(BufferedInputFile(content, filename=filename))

@router.callback_query(F.data.startswith("tool:"))
async def handle_tool(callback: CallbackQuery):
    if not callback.from_user or not callback.message or callback.message.chat.type != "private":
        await callback.answer("Use a private chat with the bot.", show_alert=True)
        return
    uid = callback.from_user.id
    state = uploads.get(uid)
    if not state or time.monotonic() - state.created_at > ACTIVE_TTL:
        uploads.pop(uid, None)
        await callback.answer("Your file session expired. Upload it again.", show_alert=True)
        return
    action = (callback.data or "").split(":", 1)[-1]
    if action == "cancel":
        uploads.pop(uid, None)
        await callback.answer("Cancelled.")
        await callback.message.answer("Current operation cancelled.")
        return
    if action == "merge":
        if state.kind != "pdf":
            await callback.answer("PDF required.", show_alert=True)
            return
        state.merge = [state.raw]
        state.waiting_for_more = True
        await callback.answer()
        await callback.message.answer("Send the next PDF (up to 5 total), then tap Finish Merge.", reply_markup=merge_menu())
        return
    if action == "finish" and (not state.waiting_for_more or len(state.merge) < 2):
        await callback.answer("Send at least one more PDF.", show_alert=True)
        return
    valid_actions = {"rotate", "split", "finish"} if state.kind == "pdf" else {"jpg", "png", "webp", "pdf"}
    if action not in valid_actions:
        await callback.answer("Operation unavailable.", show_alert=True)
        return
    if sem.locked():
        await callback.answer("The service is busy. Please retry shortly.", show_alert=True)
        return
    await callback.answer("Processing...")
    try:
        async with sem:
            if action == "rotate":
                result = await asyncio.wait_for(asyncio.to_thread(pdf_rotate, state.raw), timeout=settings.processing_timeout_seconds)
                await _deliver(callback.message, result, "rotated.pdf")
            elif action == "split":
                parts = await asyncio.wait_for(asyncio.to_thread(pdf_split, state.raw), timeout=settings.processing_timeout_seconds)
                for i, part in enumerate(parts, 1):
                    await _deliver(callback.message, part, f"page_{i}.pdf")
            elif action == "finish":
                result = await asyncio.wait_for(asyncio.to_thread(pdf_merge, state.merge), timeout=settings.processing_timeout_seconds)
                await _deliver(callback.message, result, "merged.pdf")
            else:
                result, ext = await asyncio.wait_for(asyncio.to_thread(image_convert, state.raw, action), timeout=settings.processing_timeout_seconds)
                await _deliver(callback.message, result, f"converted.{ext}")
            uploads.pop(uid, None)
            await callback.message.answer("✅ Done! Send another file anytime.")
    except ProcessingError as exc:
        await callback.message.answer(f"⚠️ {exc}")
    except asyncio.TimeoutError:
        await callback.message.answer("⚠️ Processing timed out. Try a smaller file.")
    except Exception:
        logger.exception("Processing failed")
        await callback.message.answer("⚠️ Processing failed. Try a smaller or different file.")

@asynccontextmanager
async def lifespan(app: FastAPI):
    global bot
    if settings.bot_token:
        bot = Bot(token=settings.bot_token)
        if settings.webhook_base_url and settings.webhook_secret:
            await bot.set_webhook(settings.webhook_base_url + "/telegram/webhook", secret_token=settings.webhook_secret, allowed_updates=dispatcher.resolve_used_update_types())
    else:
        logger.warning("BOT_TOKEN missing: health endpoint available, Telegram bot disabled.")
    try:
        yield
    finally:
        if bot:
            await bot.session.close()
            bot = None

app = FastAPI(title="Dml FileHub", lifespan=lifespan)

@app.get("/health")
async def health():
    return {"status": "ok", "service": "Dml FileHub", "stage": "alpha"}

@app.post("/telegram/webhook")
async def webhook(request: Request):
    if not settings.bot_token or not settings.webhook_secret or bot is None:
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
