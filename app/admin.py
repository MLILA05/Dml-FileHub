"""Owner-only Telegram administration and opt-in broadcasts."""
import asyncio
import secrets
import time
from aiogram import BaseMiddleware, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message, CallbackQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.exceptions import TelegramAPIError
from app.config import settings
from app.database import store
from app.callbacks import acknowledge
from app.keyboards import send_reply, navigate_reply

router = Router()
router.message.filter(F.chat.type == "private")
drafts = {}

def is_admin(uid):
    return str(uid) in {x.strip() for x in settings.admin_ids.split(",") if x.strip().isdigit()}

def owner_message(message):
    return message.from_user and message.chat.type == "private" and message.chat.id == message.from_user.id and is_admin(message.from_user.id)

class AccessMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        message = event if isinstance(event, Message) else getattr(event, "message", None)
        user = getattr(event, "from_user", None)
        if not isinstance(message, Message) or message.chat.type != "private" or not user or message.chat.id != user.id:
            return await handler(event, data)
        if not store.enabled:
            return await handler(event, data)
        try:
            await store.call(store.touch, user.id)
            blocked, maintenance = await store.call(store.access, user.id)
        except Exception:
            blocked = maintenance = False
            if not is_admin(user.id):
                if isinstance(event, CallbackQuery):
                    await acknowledge(event, "Service temporarily unavailable.", show_alert=True)
                else:
                    await send_reply(event, "Service temporarily unavailable.")
                return
        if (blocked or maintenance) and not is_admin(user.id):
            if isinstance(event, Message) and (event.text or "").split(" ", 1)[0].split("@", 1)[0] == "/unsubscribe":
                return await handler(event, data)
            reason = "Access is restricted." if blocked else "Dml FileHub is under maintenance."
            if isinstance(event, CallbackQuery):
                await acknowledge(event, reason, show_alert=True)
            else:
                await send_reply(event, reason)
            return
        return await handler(event, data)

def keyboard(items):
    kb = InlineKeyboardBuilder()
    for title, callback in items:
        kb.button(text=title, callback_data="admin:" + callback)
    kb.adjust(2)
    return kb.as_markup()

def panel_menu():
    return keyboard([
        ("👥 Manage users", "users"), ("📣 Broadcast", "broadcast"),
        ("📊 Statistics", "stats"), ("⚙ Bot settings", "settings"),
        ("🧾 Error logs", "errors"), ("🚦 Usage limits", "limits"),
        ("🛡 Block users", "block"), ("🛠 Maintenance", "maintenance"),
        ("🔄 Refresh", "panel")])

async def panel(message, navigation=False):
    stats = await store.call(store.stats)
    policy = await store.call(store.policy)
    rate = f"{stats['success'] / stats['jobs'] * 100:.1f}%" if stats["jobs"] else "N/A"
    sender = navigate_reply if navigation else send_reply
    await sender(message,
        "🔐 Dml FileHub — Admin Panel\n\n"
        f"Total users: {stats['users']}\nActive today (UTC): {stats['active']}\n"
        f"Files processed: {stats['files']}\nSuccess rate: {rate}\n"
        f"Completed attempts: {stats['jobs']}\nBlocked users: {stats['blocked']}\n"
        f"Daily limit: {policy['limit']} jobs\nMaintenance: {'ON' if policy['maintenance'] else 'OFF'}\n\n"
        "Statistics start from database activation.",
        reply_markup=panel_menu(), menu_screen=True)

async def authorized(message):
    if not owner_message(message):
        await send_reply(message, "This command is restricted to the owner.")
        return False
    if not store.enabled:
        await send_reply(message, "Admin database is not configured.")
        return False
    return True

@router.message(Command("admin"))
async def admin(message: Message):
    if await authorized(message):
        try:
            await panel(message)
        except Exception:
            await send_reply(message, "Admin database temporarily unavailable.")

@router.message(Command("block", "unblock"))
async def block_user(message: Message, command: CommandObject):
    if not await authorized(message):
        return
    target = (command.args or "").strip()
    if not target.isascii() or not target.isdigit() or len(target) > 16 or is_admin(int(target)):
        await send_reply(message, "Provide a valid non-owner Telegram user ID.")
        return
    try:
        found = await store.call(store.set_block, int(target), command.command == "block")
        await send_reply(message, "User status updated." if found else "User not found.", reply_markup=panel_menu())
    except Exception:
        await send_reply(message, "Unable to update user status.")

@router.message(Command("limit"))
async def update_limit(message: Message, command: CommandObject):
    if not await authorized(message):
        return
    value = (command.args or "").strip()
    if not value.isascii() or not value.isdigit() or len(value) > 4 or not 1 <= int(value) <= 1000:
        await send_reply(message, "Use /limit 20 (1–1000 jobs per UTC day).")
        return
    try:
        await store.call(store.set_policy, "limit", int(value))
        await send_reply(message, "Daily limit updated.", reply_markup=panel_menu())
    except Exception:
        await send_reply(message, "Unable to update limits.")

@router.message(Command("subscribe", "unsubscribe"))
async def subscriptions(message: Message, command: CommandObject):
    if not store.enabled or not message.from_user:
        await send_reply(message, "Subscriptions are unavailable.")
        return
    try:
        subscribe = command.command == "subscribe"
        await store.call(store.subscribe, message.from_user.id, subscribe)
        await send_reply(message, "Subscribed to bot announcements." if subscribe else "Unsubscribed from bot announcements.")
    except Exception:
        await send_reply(message, "Unable to update subscription.")

@router.message(Command("broadcast"))
async def broadcast(message: Message, command: CommandObject):
    if not await authorized(message):
        return
    body = (command.args or "").strip()
    if not body or len(body) > 3000:
        await send_reply(message, "Use /broadcast followed by your announcement (max 3000 characters).")
        return
    try:
        recipients = await store.call(store.subscribers)
        if not recipients:
            await send_reply(message, "No subscribed users yet. Users can opt in with /subscribe.")
            return
        if len(recipients) > 100:
            await send_reply(message, "More than 100 subscribers; bulk broadcast is not yet supported.")
            return
        uid = message.from_user.id
        nonce = secrets.token_hex(8)
        drafts[uid] = (nonce, time.monotonic() + 300, body, recipients)
        await send_reply(message, f"Broadcast preview — {len(recipients)} opted-in users:\n\n{body}\n\nSend now?",
            reply_markup=keyboard([("✅ Confirm send", "send:" + nonce), ("✖ Cancel", "discard:" + nonce)]))
    except Exception:
        await send_reply(message, "Unable to prepare broadcast.")

@router.callback_query(F.data.startswith("admin:"))
async def admin_action(callback: CallbackQuery):
    if not callback.from_user or not isinstance(callback.message, Message) or callback.message.chat.type != "private" or callback.message.chat.id != callback.from_user.id or not is_admin(callback.from_user.id):
        await acknowledge(callback, "Owner access required.", show_alert=True)
        return
    if not store.enabled:
        await acknowledge(callback, "Database unavailable.", show_alert=True)
        return
    if not await acknowledge(callback):
        return
    message = callback.message
    action = (callback.data or "").partition(":")[2]
    back = keyboard([("⬅ Admin panel", "panel")])
    try:
        if action in {"panel", "stats"}:
            await panel(message, navigation=True)
        elif action == "users":
            rows = await store.call(store.recent_users)
            body = "\n".join(f"{u['_id']} — {'Blocked' if u.get('blocked') else 'Active'}" for u in rows)
            await navigate_reply(message, "Recent users (up to 10)\n" + (body or "No users yet."), reply_markup=back)
        elif action == "errors":
            rows = await store.call(store.recent_errors)
            body = "\n".join(f"{r['at']:%Y-%m-%d %H:%M} UTC — {r['action']} failed" for r in rows)
            await navigate_reply(message, "Recent failed jobs (no file contents)\n" + (body or "No failures recorded."), reply_markup=back)
        elif action == "settings":
            await navigate_reply(message, f"Bot settings\nMode: {settings.bot_mode}\nMax input: {settings.max_file_size_mb} MB\nConcurrent jobs: {settings.max_concurrent_jobs}\nTimeout: {settings.processing_timeout_seconds}s (soft)\nChange runtime settings in VPS .env.", reply_markup=back)
        elif action == "limits":
            policy = await store.call(store.policy)
            await navigate_reply(message, f"Daily jobs per user: {policy['limit']}\nReset: midnight UTC\nChange with /limit 20. Failed attempts count.", reply_markup=back)
        elif action == "block":
            await navigate_reply(message, "Use /block USER_ID or /unblock USER_ID. Find IDs under Manage users. Owners cannot be blocked.", reply_markup=back)
        elif action == "maintenance":
            policy = await store.call(store.policy)
            await navigate_reply(message, f"Maintenance: {'ON' if policy['maintenance'] else 'OFF'}. This restricts new non-owner actions.",
                reply_markup=keyboard([("Enable maintenance", "maint:on"), ("Disable maintenance", "maint:off"), ("⬅ Admin panel", "panel")]))
        elif action in {"maint:on", "maint:off"}:
            await store.call(store.set_policy, "maintenance", action == "maint:on")
            await panel(message, navigation=True)
        elif action == "broadcast":
            await navigate_reply(message, "Send /broadcast followed by your message. A preview and confirmation are required. Only opted-in users receive announcements (max 100).", reply_markup=back)
        elif action.startswith(("send:", "discard:")):
            uid = callback.from_user.id
            draft = drafts.get(uid)
            if not draft or draft[0] != action.partition(":")[2] or draft[1] < time.monotonic():
                await send_reply(message, "Broadcast preview expired.", reply_markup=back)
                return
            drafts.pop(uid, None)
            if action.startswith("discard:"):
                await send_reply(message, "Broadcast cancelled.", reply_markup=back)
                return
            sent = failed = skipped = 0
            interrupted = False
            for recipient in draft[3]:
                try:
                    subscribed = await store.call(store.is_subscribed, recipient)
                except Exception:
                    interrupted = True
                    break
                if not subscribed:
                    skipped += 1
                    continue
                try:
                    await callback.bot.send_message(recipient, draft[2])
                    sent += 1
                except TelegramAPIError:
                    failed += 1
                await asyncio.sleep(0.12)
            status = "Broadcast interrupted; do not blindly resend." if interrupted else "Broadcast finished."
            await send_reply(message, f"{status} Sent: {sent}, failed: {failed}, skipped: {skipped}.", reply_markup=back)
    except Exception:
        await send_reply(message, "Admin action could not complete. Check database availability.", reply_markup=back)
