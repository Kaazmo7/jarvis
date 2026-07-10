# Memory — summarization, reminders, backups

> Split out of CLAUDE.md — detailed reference for this subsystem. Content preserved verbatim from the original phase/milestone notes.

## Memory & personality (Phase 7)

Single continuous session — `main.py` defaults `session_id` to a fixed `DEFAULT_SESSION_ID = "main"` instead of a random uuid (the frontend never persisted `session_id` across reloads, so every page load silently started a fresh, history-less session before this). No multi-conversation UI exists, so one ongoing relationship matches what's actually there.

Rolling summarization in `agent.py`: once 10+ messages have aged past `memory.get_history`'s most-recent-20 window, `_maybe_summarize()` folds them into a short standing summary (`summary` table in `memory.py`, tracked via a `last_summarized_id` cursor so the same messages never get re-summarized) via a plain completion call with no `tools` — sidesteps the local-model tool-calling flakiness documented in `HANDOFF.md`. The summary is replayed in the system prompt alongside facts (`_build_system_prompt`), so the prompt sent to the model stays bounded no matter how long the conversation runs — only the raw DB log keeps growing.

`memory.export_memory_md()` writes `backend/memory.md` (gitignored) — an auto-regenerated, human-readable dump of current facts + the rolling summary, called every time the system prompt is built. SQLite stays the actual source of truth; this is purely a window into it, not something Jarvis reads back.

## Proactive reminders (Phase 9)

No backend timer loop, no WebSocket, no Electron IPC bridge — the frontend (`frontend/app/page.tsx`) polls `GET /reminders/due` every 30s and fires a standard Web Notification for whatever comes back; this works in both a normal browser tab and Electron's renderer (Chromium-based) with zero Electron-specific code. `memory.get_due_reminders()` marks rows `delivered = 1` in the same call that returns them — no separate ack round-trip. This only works while the app process is running (even minimized), not after it's fully quit — an accepted limitation rather than building an OS-level always-on service.

Reminders are created via three new agent tools — `create_reminder`, `list_reminders`, `cancel_reminder` — handled inline in `agent.py`'s `_run_tool`, the same tier as `save_fact`/`forget_fact` (not approval-gated; nothing here mutates the host). `_build_system_prompt` now includes the current date/time so the model can resolve relative phrasing ("in 30 minutes," "tomorrow at 9am") into an absolute ISO timestamp itself — and `memory.get_due_reminders()`'s due-check compares against a Python-computed `datetime.now().isoformat()`, not SQLite's `CURRENT_TIMESTAMP` (UTC, space-separated — not lexicographically comparable to the model's local, T-separated ISO strings).

## Memory durability / backup (VISION.md Milestone I)

The entire relationship with Jarvis lives in **one SQLite file** (`backend/jarvis.db` — facts, rolling summary, conversation history, reminders, tasks, notes, contacts, transactions, task results, device tokens). This adds scheduled, consistent snapshots so one corruption or bad disk doesn't lose everything. No new broker/ORM (per VISION's "What NOT to do") — a lifespan task + stdlib, mirroring `_briefing_loop`/`local_voice`.

**Mechanism — `VACUUM INTO`** (`memory.backup_db()`): one SQL statement over an `aiosqlite` connection produces a consistent, compacted copy — no torn-file risk (the DB uses the default rollback journal, so a plain `shutil.copy` could capture a half-written file). Verified `VACUUM INTO ?` parameter binding works on the bundled SQLite (3.49.1). `resolve_backup_dir(settings)` is the single source of truth for the snapshot location, shared by the loop and the CLI so they never drift.

**Cadence/retention — `main._backup_loop()`**: snapshot on startup **and** every 24h (`_BACKUP_INTERVAL_SECONDS`), keeping the newest `_BACKUP_KEEP = 7` (timestamped `jarvis-YYYYMMDD-HHMMSS.db`, pruned by sorted-name — second-resolution timestamps never collide, and `VACUUM INTO` errors on an existing dest). Both are module constants, not settings — config surface stays minimal.

**Default ON** — a deliberate break from the OFF precedent of every prior loop (`briefing`/`local_voice`): it's the one loop where OFF defeats the point, has no external dependency, and is one VACUUM of a sub-MB file per day. Toggleable via `BACKUP_ENABLED`; `BACKUP_DIR` (blank = `backend/backups/`, gitignored) can point at a OneDrive/Dropbox-synced folder for the cheapest **offsite** copy — a local-only backup dies with the disk. Both are `_FIELDS` entries (`restart_required` — the loop and dir are only read at startup) with a "Backups" section in Settings.

**Restore — `backend/manage_backups.py`** (mirrors `manage_devices.py`, talks to the DB/filesystem directly, no running backend needed): `backup` (on-demand snapshot), `list`, `restore <name>` (saves the current DB to `jarvis.db.pre-restore` first, then copies the snapshot over `jarvis.db` — stop the backend first, restart after).

**Test-isolation note:** `main`'s lifespan starts `_backup_loop()` under the **real, unpatched** settings (`main` captured `get_settings` at import — the same leak `no_local_voice` addresses), so under TestClient it would snapshot the real DB into `backend/backups/`. A `no_backup_loop` autouse fixture in `tests/conftest.py` replaces `main._backup_loop` (not `memory.backup_db`, which `test_memory.py` calls directly) with a no-op. `test_memory.py` covers `backup_db` (readable-snapshot round-trip + retention pruning); no test for the CLI or the loop timing (same convention as `manage_devices.py`/`_briefing_loop`).
