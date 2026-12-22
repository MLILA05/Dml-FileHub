# Dml FileHub Roadmap

## Phase 1 — Foundation (alpha)
- [x] Source structure and contributor instructions
- [x] Secure Telegram webhook and health route
- [x] Welcome/help/tools/privacy/cancel
- [ ] Verify fresh-reply navigation, command menu and post-conversion actions on live Telegram
- [x] PDF and image detection
- [x] PDF merge, rotate and limited split
- [x] Image to JPG/PNG/WebP and PDF
- [ ] Live Telegram testing with real credentials
- [ ] VPS long-polling deployment and health verification (owner selected VPS instead of Render)
- [ ] Verify polling startup/shutdown, bot commands and supervisor restart

## Phase 2 — Reliability
- [x] Reference-only bounded sessions, expiry and stale-button protection
- [x] Bounded downloads and aggregate PDF merge size cap
- [x] Local health and session tests
- [ ] MongoDB Atlas Free users and durable session state
- [ ] Daily usage limits with atomic counters
- [ ] Job lifecycle with recovery and idempotency
- [ ] Better file-type detection and actual PDF complexity bounds
- [ ] English and Swahili localization
- [ ] Stronger CPU, memory and timeout containment

## Phase 3 — More processing
- [x] Extract selectable PDF text (not OCR)
- [ ] PDF compress, page extraction, protect and unlock
- [ ] Office conversions (licensing and memory review first)
- [ ] OCR for EN and SW (resource benchmarks required)
- [ ] ZIP secure extraction and creation
- [ ] Audio and video (only after free-instance benchmarking)

## Phase 4 — Operations
- [ ] Owner-only /admin, stats and maintenance
- [ ] Error rate metrics, health diagnostics and tests
- [ ] User documentation and privacy refinement

Never promise features marked [ ] as available.
