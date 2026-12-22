# Changelog

All meaningful development changes must be recorded here. Each AI assistant or developer **must read this file before coding** and append an entry after changes.

## [Unreleased] - 2026-12-22 (video-verified active menu transitions)

- Re-inspected the reference at 30–35 seconds: active navigation text and buttons change together without adding a new bubble; older chat remains. Use a single native Telegram edit for the current tracked temporary user/admin menu, including upload instructions and Back. Never delete chat messages or overwrite file results, action confirmations or untracked historical menus.
- Preserve the markup-only collapse and send-failure recovery for ordinary new replies. Persist the temporary-screen flag with the current keyboard ID; older records without the flag are treated as protected. Telegram controls the actual transition animation.
- Added regression tests for edit-in-place, protected results, older menus, unchanged menus and edit fallback; runtime verification pending on VPS.

## [Unreleased] - 2026-12-22 (animated keyboard collapse)

- Owner clarified that all prior messages must remain visible; only buttons should disappear with Telegram's native transition. Removed in-place message text edits from navigation. Known inline keyboards are cleared via editMessageReplyMarkup before a new reply, with a 200 ms transition interval. No chat messages or documents are deleted.
- If sending fails, restore known markup where possible. Unknown persisted keyboard markup is safely cleared after a new reply succeeds. MongoDB retains only latest keyboard message ID; obsolete screen flags are cleared during updates. Telegram client controls the actual animation, so identical animation on all clients cannot be guaranteed.
- Reworked keyboard tests for call ordering, preserved text, recovery and failed cleanup. Local pytest/aiogram unavailable; syntax check only. Verify actual Telegram animation on owner VPS after restart. No credentials modified.

## [Unreleased] - 2026-12-22 (hybrid conversation navigation)

- Owner reference video shows current navigation panels changing in place while actions create fresh replies. Implemented hybrid private-chat navigation: edit only the latest tracked menu screen, append a new message for older menus, uploads, cancellations, conversions and admin state changes. Result messages and documents stay intact; obsolete buttons are removed on successful fresh delivery.
- Persisted navigation-screen flag beside the latest keyboard ID in MongoDB; old records without flag are treated as non-editable. Identical edits do not produce duplicate messages; failed Telegram edits fall back to a fresh menu.
- Added tests for current-menu editing, preserved results, old-menu fallback, unchanged edits and failed edit recovery. Previous owner-reported suite: 39 passed. Local runtime lacks aiogram and pytest; new tests pending on VPS. No credential or hosting changes.
- Next: update under Supervisor and verify current menus, back navigation, upload, completion and admin panel on Telegram.

## [Unreleased] - 2026-12-22 (clean Telegram conversation keyboards)

- Owner requested that previous reply buttons disappear when the bot sends the next response. Centralized private conversation replies for user menus, file operations and admin panels: send the new message first, then remove previous tracked and clicked legacy inline keyboards without altering message text or documents.
- Added bounded per-chat tracking with fixed lock stripes. Persist the latest keyboard message ID in the existing MongoDB user document when configured; no message content stored. Failed sends preserve previous controls. Telegram may refuse edits to deleted/older messages; cleanup is best effort. Untracked old menus predating the update can be cleared when clicked.
- Added regression tests for sequential replies, plain replies, chat isolation, legacy clicks, failed sends and persisted keyboard recovery. Local pytest/aiogram unavailable; static syntax check only. Verify manually after pulling and restarting via Supervisor. No credentials or additional paid resources.

## [Unreleased] - 2026-12-22 (VPS process supervision)

- Owner requested continuous operation and automatic restart after closing SSH. Added a user-owned Supervisor configuration with single polling process, loopback health port, automatic child restart, bounded startup retries, private local control socket and rotating logs. No root or paid services required.
- Added deployment-only Supervisor dependency, ignored local .run runtime directory, and documented start/status/log/stop/restart/update commands.
- Supervisor config inspected against official configuration documentation and statically validated. Local runtime lacks Supervisor, aiogram and pytest; no live supervisor process was started or verified from this environment. Previous user-reported baseline: 28 tests passed.
- Next: stop existing foreground Uvicorn, pull main, install deployment dependency, launch Supervisor on VPS, verify RUNNING, health and Telegram, then reconnect SSH to verify persistence. Full VPS restart persistence requires provider or OS startup configuration; health failures without process exit are not automatically restarted.

## [Unreleased] - 2026-12-22 (expired Telegram callbacks)

- Owner VPS reported 28 tests passed with 3 warnings and successful polling startup. An old callback produced TelegramBadRequest (query is too old / invalid query ID).
- Added centralized acknowledgment for home, tool, admin and access middleware callbacks. Ignore only Telegram's expired/invalid query errors; unexpected errors still propagate. Failed acknowledgment stops navigation, admin actions, conversion quota reservation and file-session mutation. Existing pending Telegram messages are not dropped.
- Added regression tests for expired navigation, cancel, rename, merge, conversion and maintenance callbacks, and unrelated API errors. Full new test suite remains pending on VPS (local runtime missing aiogram and pytest).
- Known limitation: sequential polling can delay callbacks behind long-running jobs. Tap a fresh button or /menu if a callback times out. Durable background work remains pending.

## [Unreleased] - 2026-12-22 (expanded PDF tools and MongoDB admin)

- Owner approved existing MongoDB Atlas and confirmed personal Telegram owner ID. Configure ADMIN_IDS and MONGODB_URI privately in VPS .env; no actual credentials or owner identifier committed. Database startup verifies connection when configured; no live Atlas connection yet verified.
- Added detailed PDF/image metadata, actual byte-size summaries, lossless PDF compression (returns original if no smaller), selectable-text-only DOCX export, bounded PDF-to-PNG (10 pages), filename sanitization and rename workflow. Real status messages only, no fabricated progress.
- Expanded home with Document tools, Extract text, My account, About. Existing navigation sends fresh replies. Unsupported categories remain hidden (video/audio/ZIP/OCR/translation/summarization/password protection/locale).
- Added persistent MongoDB user metadata, UTC job quota reservation, job outcomes and owner-only /admin. Admin includes real counts, recent users/failures, settings, block/unblock, quotas, maintenance and preview-confirmed opt-in broadcast (max 100 recipients, sequential). No raw file data or filenames stored in MongoDB. Admin disabled without DB, and non-owner actions restricted on DB failure when configured.
- Local direct smoke tests with real PDFs verified page count, image rendering, compression non-growth and measurable reduction, filename safety, and readable DOCX text. Syntax checked all changed Python. Full pytest/import tests remain unavailable locally (aiogram, pytest, pymongo absent); new tests for admins, menu and processing added. Verify on VPS before production. No new paid resources.
- Next: rotate exposed credentials, configure Atlas network access if needed, pull, install dependencies and run pytest, start polling and test /admin, quota, file tools and /health. Broadcast delivery, DB behavior and VPS memory under adversarial PDF inputs remain unverified. Durable jobs and localization still pending.

## [Unreleased] - 2026-12-22 (Telegram reply and conversion flow)

- Owner videos confirm the initial menu buttons and image-to-PDF delivery work, but navigating older menu messages in place is awkward and completed conversions lack action buttons.
- Changed home callbacks to send new messages at the bottom, preserving earlier message text. Added a completion/recovery keyboard with Send again, Main menu and Cancel. Consumed conversion keyboards are cleared where possible; pending operation cancellation is explicit and does not terminate already-running conversion threads.
- Added a Cancel button to the selection keyboard, /menu command, and best-effort private-chat Telegram command registration. Existing file operations and session checks are preserved; send again prompts a new upload and clears the current user's pending selection.
- Updated menu and polling tests, including fresh replies without edits and the success keyboard. Local test execution still lacks pytest and aiogram; syntax verification only. Verify behavior on the VPS after pulling and restarting. No credentials or paid resources added.

## [Unreleased] - 2026-12-22 (Telegram welcome navigation)

- Owner screenshot confirms the live bot responds to /start, but the old response lacks inline buttons. Several replies are visible; the screenshot alone does not establish the cause or whether replay protection is needed for those replies.
- Added a real inline home menu with Upload a file, PDF tools, Image tools, Help, Privacy and Cancel operation. Category pages explain implemented operations; the attachment button instructs the user how to send files because bots cannot open the native attachment picker. Back navigation and private-chat/owner checks are included; existing file conversion menus are unchanged.
- Added nine parameterized/individual menu tests; corrected the legacy webhook health test to explicitly choose webhook mode even when .env sets polling. Baseline on owner VPS was 9 passed before the polling update; current environment lacks pytest and aiogram, so post-change runtime tests and live button verification are pending.
- Next: stop the running VPS process, pull main, run tests, restart polling, check /start and real file conversion, verify /health and configure process supervision. No credentials committed or paid resources created.

## [Unreleased] - 2026-12-22 (VPS long polling)

- Owner verified Python 3.12.3, Git 2.43.0, approximately 979 MiB RAM and 24 GB available storage. VPS baseline: 9 tests passed, one Starlette deprecation warning (owner-reported terminal output).
- Added explicit BOT_MODE=polling, preserving default webhook mode. Polling uses a single sequential dispatcher, deletes a prior webhook without dropping pending updates, rejects inbound webhook requests, reports polling-task availability at /health and closes the Telegram session during shutdown.
- Added mocked startup/shutdown and missing-token tests, and VPS startup instructions. Post-change tests and live polling must be run on the VPS; local runtime lacks aiogram and pytest. Health is a task-liveness check only, not evidence of Telegram delivery. No secrets committed.
- Next: pull main on the VPS, run tests, configure a private .env, start on loopback, verify /health and /start, then select an available process supervisor. MongoDB remains pending; no paid infrastructure created.

## [Unreleased] - 2026-12-22 (VPS deployment pivot)

- Owner explicitly chose their existing VPS instead of Render; no new paid infrastructure is authorized.
- Attempted an SSH TCP connection to the owner-supplied endpoint. The execution environment reported network unreachable before authentication. No remote changes were made.
- The supplied SHA256 value is an SSH key fingerprint, not an authentication credential. Do not request or commit the private key.
- Current bot uses an HTTPS webhook. For VPS hosting without public HTTPS ingress, plan a tested long-polling transport and a supervised process with local health checks. Confirm VPS access and Python runtime before deployment.
- MongoDB remains unimplemented. No live bot or public health endpoint has been verified.

## [Unreleased] - 2026-12-21 (Telegram credential verification and deployment retry)

- Owner reported completing repository authorization, but the subsequent direct Render Free service creation request in the approved My Workspace still returned HTTP 400: invalid repository. Both authorized workspace service lists were checked; neither contains Dml FileHub.
- GitHub authorization browser page still showed an unsuccessful passkey authentication; repository integration permission remains unverified.
- Telegram Bot API getMe returned HTTP 200 and confirmed @Dmlfilehubbot. The separately supplied numeric ID differs from the verified bot ID; do not configure it as an administrator without owner confirmation.
- MongoDB credentials were supplied for future configuration, but this alpha does not implement MongoDB and no live service exists to configure. No credentials were written to source control.
- No live deployment or public health endpoint exists. No paid resources were created and no other services were changed.

## [Unreleased] - 2026-12-21 (alternate authorized workspace)

- Owner approved deploying in the replacement Render API key's My Workspace, where five existing GitHub-backed Free services were verified. No existing service was modified.
- Direct service creation in that workspace with both the canonical repository HTTPS URL and the .git clone URL returned HTTP 400: invalid repository. Verified no Dml FileHub service was present before retrying.
- Render GitHub App authorization page was opened, but GitHub sign-in via passkey failed. No changes to GitHub App permissions were made.
- Render's build-sources list returned HTTP 200 with no sources. Shared build reuse requires separate access and may consume billable pipeline minutes; no additional resources were provisioned.
- Next: grant the Render GitHub App access to this specific repository, then retry via the approved API key and verify the live health endpoint. The exact reason for Render's repository refusal is not yet confirmed.

## [Unreleased] - 2026-12-21 (dashboard creation attempts)

- Owner cleared onboarding survey. Dashboard recognized the public Git repository MLILA05/Dml-FileHub and populated Python runtime, main branch and the expected build/start commands.
- Selected Free ($0/month, 512 MB), Frankfurt, /health, and attempted to create the web service. Render returned "This action is not allowed."
- Retried after reconnecting the public repository, disabling auto-deploy and removing the optional project association. Same refusal. Verified through the authorized API that Membe's workspace still has zero services.
- Deployment is blocked by Render's service-creation refusal, not a build error. Exact cause remains unknown; check Git provider authorization and any account verification or service-creation restrictions with Render support. Do not provision paid resources. No live health endpoint exists yet.

## [Unreleased] - 2026-12-21 (Render dashboard diagnosis)

- Authenticated the approved Membe's Render workspace in the dashboard and confirmed the Git Deployment Credentials list is empty. The API key remains valid; it does not establish Git provider access.
- Render's required first-time welcome survey currently blocks the web service configuration screen. Await owner-provided survey answer; then connect the repository or use the public Git repository option and create a Free web service.
- No service created, live health check not performed, and no paid resources used.

## [0.2.0-alpha] - 2026-12-21

### Changed
- Pending sessions retain only Telegram file IDs, size and detected format; raw uploads are discarded after signature validation and re-fetched for conversion.
- Added bounded 500-session storage, five-minute inactivity expiry, unique callback session nonces, private-chat command filter, already-consumed callback rejection and 20 MB combined PDF merge input limit by default.
- Added streaming download size enforcement, serialized downloads, and processing capacity protection while timed-out converter threads exit.
- Added selectable text extraction from PDF as UTF-8 TXT. Scanned PDFs report that OCR is required.
- Fixed local .env loading and documented the actual privacy and resource limitations.
- Deployment deferred at owner's request; repository visibility unchanged.

### Tests
- Baseline: 3 passed. Updated suite: 9 passed using Python 3.12, including actual PDF text extraction, blank PDF rejection, session capacity/expiry, stale callback rejection, download cap, existing converters and local health/unconfigured webhook.
- Two non-blocking dependency deprecation warnings observed. No live Telegram or Render validation performed.

### Known issues
- Webhook still processes synchronously before acknowledging updates; durable queues and replay protection are not implemented.
- Converter thread timeout is soft, not an OS-level hard stop; memory/CPU containment remains incomplete.
- Session metadata is pruned lazily, not on a timer; files are re-downloaded for conversion (additional bandwidth). Concurrent uploads and file complexity need further load/adversarial testing.
- MongoDB, localization, admin, OCR, office and media tools remain pending.

### Next
- Introduce bounded webhook intake, duplicate update detection and restart-safe job processing.
- Add process-level conversion containment and resource budgets.
- Continue additional PDF/image tools, then MongoDB and localization.

## [Unreleased] - 2026-12-21 (API authentication follow-up)

### Verified
- Owner-supplied Render API credential authenticated successfully: HTTP 200 from the owners and services endpoints. The credential belongs to Membe's workspace; the owner explicitly approved deploying there on Free only.
- Independently confirmed GitHub's public repository metadata and main branch via HTTP 200 responses.
- Tried Render's official service creation API directly with both the repository URL and canonical .git clone URL, explicitly specifying the Free plan, Frankfurt, Python runtime and /health. Both attempts returned HTTP 400: invalid repository.
- The workspace contained zero services before the retry. No successful service creation or paid resource was reported.
- Local git remote inspection could not complete due to a certificate-chain error; TLS verification was not disabled.

### Blocker and next step
- Render authentication is not the blocker. Repository access/connection needs to be checked in the authenticated Render dashboard. The exact cause is unconfirmed. Connect or reauthorize the GitHub deployment integration for MLILA05/Dml-FileHub, then retry the Free service creation.
- Health endpoint cannot be verified live until the service is deployed. No secret was recorded in tracked files.

## [Unreleased] - 2026-12-21

### Deployment investigation
- Confirmed repository rename to `MLILA05/Dml-FileHub`, public visibility, default branch `main`, and access to the committed source.
- Confirmed `render.yaml` specifies a Free Python web service and `/health`; the route exists in the FastAPI app.
- Connected Render workspace was reachable but had no services. Service creation with the verified canonical Git clone URL (including `.git`) and Free plan returned HTTP 400 `invalid repository`, even with auto-deploy disabled.
- Opened Render dashboard deployment flow; it redirected to sign-in. Secure sign-in was not completed, so the GitHub integration could not be inspected or repaired in the dashboard.
- No service created, no paid resources provisioned, and no live health response verified. No user credentials added to GitHub.

### Next
- Sign in to Render and connect or reauthorize the GitHub integration for this specific repository, or select the public Git repository source. Select the Free instance type and verify the build/start commands and health path from `render.yaml`.
- After service creation, verify deploy status and an actual HTTP response from `/health`. Configure Telegram secrets separately in Render and run end-to-end bot tests before public use.

## [0.1.0-alpha] - 2026-12-21

### Added
- Initial Telegram-only Dml FileHub foundation (Python/FastAPI/aiogram).
- Health endpoint and secret-verified webhook ingestion.
- Welcome, help, tools, privacy and cancel commands.
- Automatic PDF and image detection using file signatures.
- Inline tool selection with per-user callback ownership checks.
- PDF operations: merge two or more PDFs (session workflow), rotate pages, split into per-page PDFs (max 10).
- Image operations: convert JPG/PNG/WebP and image to PDF.
- Output delivery through Telegram, temporary per-job directories and cleanup.
- Environment configuration, Render Free configuration, smoke tests and GitHub handoff guidelines.

### Security
- Webhook secret check; no files accepted from group chats.
- 20 MB size cap, bounded concurrent processing, process timeout, actual signature checks, and download size enforcement.
- No sensitive credentials in tracked files.

### Verification
- GitHub Actions Python test workflow added; no successful CI run verified yet.
- Local test execution blocked because the execution container cannot resolve github.com.
- Render Free service creation attempted but Render rejected the repository URL as an invalid repository. The actual repository name ends in a period; recommend renaming it to Dml-FileHub in GitHub Settings before retrying.
- Automated unit tests provided in `tests/`; execute with `python -m pytest -q`.
- Live Telegram interaction and Render deployment **not yet verified**.

### Limitations / known gaps
- Uploaded files are currently held in memory during operations, not written to isolated on-disk temporary folders. This must be corrected or bounded more strictly before public release.
- Webhook currently awaits processing; redesign with fast acknowledgment and durable jobs before production traffic.
- asyncio.to_thread timeout cannot terminate a running native converter thread; OS-level worker/resource isolation is future work.
- MongoDB integration, persistent queue, crash recovery, usage analytics, daily quotas, Swahili translations, and advanced file tools are not implemented.
- In-memory merge workflow resets on Render sleep/restart.
- Resource limits on the free instance mean larger conversions may fail.
- More comprehensive malicious-PDF, memory-limit and concurrency tests are required.

### Next actions
1. Validate tests and small real-file workflows locally.
2. Configure BOT_TOKEN, WEBHOOK_SECRET, and WEBHOOK_BASE_URL as Render secrets.
3. Deploy and verify a basic PDF/image conversion via actual Telegram client.
4. Add MongoDB-backed state and safe daily quotas.
5. Build remaining tools progressively, within Render Free constraints.

---

## Template for future entries

## [VERSION] - YYYY-MM-DD
### Changed
- ...
### Tests
- ...
### Known issues
- ...
### Next
- ...
