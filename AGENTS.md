# Instructions for every coding AI (Cursor, Grok Build, ChatGPT)

**MANDATORY FIRST STEPS**
1. Read this file, README.md, CHANGELOG.md, ROADMAP.md, and actual source code before editing.
2. Run `python -m pytest -q` and check imports before work; record any pre-existing failures.
3. Inspect Git status. Preserve existing functionality and user design choices.
4. Implement one coherent set of changes at a time, test it, and update CHANGELOG.md in the same commit.
5. Log the date, changes, tests, known issues, and next task. Never claim untested code is working.
6. Never delete or rewrite prior changelog entries. Add entries under a new heading.
7. Do not commit any secrets or .env files. Rotate exposed tokens promptly.

## Product contract
- Brand is **Dml**, not DML. Name is Dml FileHub.
- V1 is Telegram bot only (no website, no Mini App).
- Hosting: use the owner's existing VPS; Render Free is a fallback only. No new paid resources unless the owner explicitly approves payment.
- Global target: English and Swahili eventually.
- Show only genuinely implemented operations in the Telegram UI.
- Protect user files: private chat only, format checks, size limits, unique job folders, cleanup, callback ownership, bounded processing.
- No fabricated progress, features, or admin statistics.
- Prefer open-source libraries, but review their licensing.
- Warn about Render Free cold starts, ephemeral filesystem, and lack of durable jobs.

## Engineering rules
- Keep bot transport separate from file processors.
- Treat uploaded files as malicious and check bytes, not just extensions.
- Do not run shell commands on user-supplied filenames.
- Sanitize file output names.
- Validate Telegram webhook secret, and make webhook registration conditional on configured external HTTPS URL.
- Use explicit errors, short user messages, and private error logs.
- Test with real small fixtures and security edge cases.
- Protect all personal data and avoid storing raw file content in MongoDB.
- Do not start paid infrastructure, or deploy real secrets without explicit review.
- Before changing deployment, verify the existing VPS process and avoid duplicate bot instances. If using Render, verify the Free plan and existing service status.

## Handoff
At the end of each session: update CHANGELOG.md, ROADMAP.md, explain what's working vs unimplemented, and provide exact commands for the next AI.
