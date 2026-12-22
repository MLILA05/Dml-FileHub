# Dml FileHub

Telegram-first smart file assistant. Built with Python, aiogram 3, FastAPI, and a privacy-first processing pipeline. Supports the owner's existing VPS and Render Free, with honest limits.

## Current stage
**Foundation / alpha.** Implemented: webhook receiver, welcome/help/tools/privacy commands, PDF and image upload detection, safe temporary download, PDF merge using an interactive multi-file workflow, PDF splitting into single pages (maximum 10 pages), PDF rotation, image conversion to JPG/PNG/WebP, image-to-PDF conversion, selectable PDF text extraction, bounded file downloads and reference-only sessions.

Added PDF metadata, lossless compression, text-only Word export, page rendering, rename and optional MongoDB-backed admin controls. Not yet implemented: layout-preserving Word conversion, PDF password protection/unlock, translation, summary, video, audio, OCR, ZIP, full localization and advanced processing. These are planned, not production features.

## Start here (for any AI or developer)
1. Read [AGENTS.md](AGENTS.md).
2. Read [CHANGELOG.md](CHANGELOG.md) and [ROADMAP.md](ROADMAP.md).
3. Inspect the actual code and run tests before making changes.
4. Record each change in CHANGELOG.md.

## Local start
1. Install Python 3.12 and create a virtual environment.
2. `pip install -r requirements.txt`
3. Copy `.env.example` to `.env`, provide BOT_TOKEN and WEBHOOK_SECRET.
4. `uvicorn app.main:app --host 0.0.0.0 --port 10000`
5. For a public webhook, set WEBHOOK_BASE_URL to the HTTPS URL of your running service. Telegram cannot reach localhost directly.

Render: deploy a **Free** Python web service. Add BOT_TOKEN, WEBHOOK_BASE_URL, WEBHOOK_SECRET in Render environment variables, then deploy. The service sleeps when idle; it is not appropriate for heavy media conversions or reliable sustained background jobs.

## VPS start (long polling)

Use a single process per bot token. Stop any existing bot instance before switching modes. Polling removes an existing Telegram webhook without dropping pending updates; no domain or inbound public port is required.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
chmod 600 .env
```

Edit the local `.env`: set `BOT_MODE=polling` and provide your Telegram bot token. Leave both webhook variables blank. Do not commit the actual file. Then:

```bash
python -m pytest -q
python -m uvicorn app.main:app --host 127.0.0.1 --port 10000
```

From a separate terminal on the VPS, run `curl -fsS http://127.0.0.1:10000/health`. Polling health checks whether the task is active, not whether Telegram has delivered a message. Test /start and a small file through the Telegram client. For continuous operation, configure Supervisor below.

## Keep the VPS bot running with Supervisor

No root access or systemd is required. Stop the foreground Uvicorn process with Ctrl+C first; do not run two instances with the same bot token. From the repository:

```bash
source .venv/bin/activate
python -m pip install -r deploy/requirements.txt
install -d -m 700 .run
chmod 600 .env
.venv/bin/supervisord -c deploy/supervisord.conf
.venv/bin/supervisorctl -c deploy/supervisord.conf status
```

Wait for RUNNING, then verify `curl -fsS http://127.0.0.1:10000/health` and /start. Supervisor daemonizes independently of SSH, restarts a running child on exit, retries startup failures up to ten times, and rotates private logs. If it reports FATAL, inspect logs and correct the startup issue before restarting. It does not reboot the VPS or restart itself; VPS/container reboots need a provider startup command or OS service/cron configuration. Health endpoint failures without process exit are not automatically restarted by this configuration.

```bash
.venv/bin/supervisorctl -c deploy/supervisord.conf status
.venv/bin/supervisorctl -c deploy/supervisord.conf tail -f dml-filehub
.venv/bin/supervisorctl -c deploy/supervisord.conf restart dml-filehub
.venv/bin/supervisorctl -c deploy/supervisord.conf stop dml-filehub
.venv/bin/supervisorctl -c deploy/supervisord.conf start dml-filehub
```

When updating the app: stop it with supervisorctl, pull and install dependencies, run tests, then start with supervisorctl. Never start a second foreground Uvicorn process while Supervisor is running. The `.run/` folder is ignored by Git and contains only local runtime files/logs.

### Commands
`/start`, `/menu`, `/help`, `/tools`, `/privacy`, `/cancel`. The /start welcome screen has inline buttons for uploading, PDF tools, image tools, help, privacy and cancellation. User and admin navigation replaces only the active temporary menu's text and buttons together using a native Telegram message edit; earlier messages and files are preserved. Conversion results, confirmations and ordinary replies are not replaced. When sending a fresh reply, known old inline keyboards collapse via a markup-only edit before delivery. If sending fails, known keyboards are restored where possible. Untracked persisted keyboards are cleared after successful delivery for safety. Animation rendering depends on the Telegram client. MongoDB keeps the latest keyboard message ID and temporary-screen flag for restart recovery; older untracked messages can only be cleaned when clicked. Expired button clicks are ignored safely; tap a new button or send /menu again if an old click timed out. After a conversion, use Send again, Main menu or Cancel. The Telegram command menu is registered on startup. Tool-category buttons explain supported operations; attach a PDF or image in a private chat to get the actual conversion buttons. PDF merge: attach the first PDF, choose Merge, send a second PDF, then tap Finish Merge. Merge state stores only Telegram file references (not raw files), expires after five minutes of inactivity, and is lost on restart. Each merge is capped at five PDFs and 20 MB combined by default.

### Owner administration (MongoDB)
Set `MONGODB_URI` to the owner-provided Atlas URI, `MONGODB_DATABASE=dml_filehub`, and `ADMIN_IDS` to comma-separated authorized Telegram user IDs in the private VPS .env. Do not add the actual URI to GitHub. Atlas must allow the VPS outbound IP and the configured database user must have read/write access. With the database configured, failed connection prevents startup; without it, the base bot works but accounts, quotas and admin are unavailable.

`/admin` shows real user and job statistics, recent users, failed operations, runtime settings, limits, user blocking and maintenance. `/limit 20` changes the daily job limit (UTC), `/block USER_ID` and `/unblock USER_ID` manage known users. Owner is exempt from maintenance, blocks and quotas. Job attempts reserve quota before processing; a failed attempt counts. Stats are based only on recorded activity since database activation. `/broadcast MESSAGE` previews a broadcast to at most 100 opted-in users; explicit confirmation is required. Users opt in/out with /subscribe or /unsubscribe. Broadcasting is sequential and not restart-safe.

### File tools
PDF compression is lossless and returns the original if no smaller output is produced. Word conversion extracts selectable text only (no OCR or layout fidelity). PDF to images renders up to 10 PNG pages with bounded dimensions/output bytes. Rename preserves the actual extension. Result summaries measure real input and output sizes; no simulated progress percentages.

### Privacy
With MongoDB enabled, Telegram numeric IDs, last activity, subscription/block settings, the latest keyboard message ID, daily counts, and job results are stored. No file content, filenames or actual document text are stored in MongoDB. Raw file data is held in memory only during validation and conversion; waiting sessions retain Telegram file IDs and metadata, not uploaded bytes. Sessions expire for use after five minutes; stale references are pruned on subsequent activity. Logs must not include file contents. Files also exist on Telegram infrastructure; deleting local temporary files does not delete Telegram copies.

### Limits
20 MB upload (configured); 10-page splitting; 1 concurrent processing job per instance; 120-second soft conversion timeout (threads cannot be terminated and capacity remains occupied until they finish); current Telegram hosted Bot API download limitations also apply. Initial single-instance in-memory state is not durable.

### Deployment warning
The bot will not process Telegram requests without a valid BOT_TOKEN. Webhook mode additionally requires WEBHOOK_SECRET and public HTTPS. Do not commit tokens, Render keys, or MongoDB credentials. Review AGENTS.md before continuing.
