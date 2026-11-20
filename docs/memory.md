# Memory — summarization, reminders, backups, sleep-time consolidation, heartbeat

> Split out of CLAUDE.md — detailed reference for this subsystem. Content preserved verbatim from the original phase/milestone notes.

## Memory & personality (Phase 7)

### Tiered turn memory

Jarvis no longer sends every saved fact with every request. A turn receives
**pinned facts** (durable user preferences/constraints), query-relevant facts,
a few relevance-and-recency-ranked prior outcomes from the active conversation,
and the compact session summary. With Semantic Memory enabled, local embedding
retrieval adds a few related facts or notes. Prior outcomes are marked as
potentially stale so changing information is verified.

This implements a local, SQLite-native version of hierarchical agent memory:
no hosted vector database or separate memory service is required. Pin a fact in
Settings → Memory when it must be always available; edit or delete it there
when it changes.

### Architecture decision: tiered local memory, not a graph service

The project evaluated three established patterns before adopting the current
design:

| Pattern | Strength | Why it is or is not the Jarvis default |
| --- | --- | --- |
| Hierarchical/virtual context | Keeps a small working context while moving relevant durable information into it | **Adopted.** Pinned facts, selected facts, prior outcomes, and summaries map naturally to Jarvis's local SQLite data. |
| Relevance + recency + reflection | Retrieves useful past observations while retaining compact higher-level summaries | **Adopted.** Query term overlap plus recency rank facts/outcomes; the rolling conversation summary supplies the reflection layer. Semantic Memory adds local embedding relevance when enabled. |
| Temporal knowledge graph | Tracks entities, relationships, and changing facts across many sources | **Deferred.** It is valuable for multi-user or enterprise data integration, but adds a service, schema/ingestion complexity, and latency that are not justified for one dorm-room assistant today. |

The evaluation was informed by *MemGPT: Towards LLMs as Operating Systems*
(hierarchical virtual context), *Generative Agents* (memory-stream retrieval,
reflection, and recency/relevance), and Zep/Graphiti's temporal knowledge-graph
work. The first two patterns give Jarvis the practical benefits it needs now;
the third is a future migration path if Jarvis begins ingesting durable,
time-varying information from many accounts or people.

#### Turn assembly order

1. **Pinned memory** — user-marked durable constraints and preferences. Always
   injected, bounded to eight entries.
2. **Relevant saved facts** — lexical overlap with the current turn, bounded to
   six entries. Pinned facts are not duplicated.
3. **Relevant prior outcomes** — up to three assistant outcomes from the active
   conversation, ranked by relevance then recency. They are labelled potentially
   stale so the model verifies changing facts.
4. **Semantic matches (optional)** — up to three local embedding matches from
   facts or notes, only when Semantic Memory is enabled and its local model is
   available.
5. **Rolling summary** — the compact cross-turn session summary.

This ordering is intentionally bounded and progressive: it avoids paying token
and attention cost for unrelated memories while still preserving user-chosen
constraints. The source of truth remains SQLite; embeddings are an optional
retrieval index, never the only copy of information.

#### Operating guidance

- Use **Pin** for identity, safety constraints, preferred room behavior, and
  stable defaults that should influence nearly every conversation.
- Correct a fact rather than adding a competing variant. Updating a fact keeps
  its pin state and refreshes its semantic index when enabled.
- Do not pin temporary plans, current schedules, device state, or web facts.
  Those can change and should be retrieved from their authoritative tools.
- Re-evaluate a temporal graph only when Jarvis needs durable relationships and
  historical validity across multiple people, services, or event streams.

Single continuous session — `main.py` defaults `session_id` to a fixed `DEFAULT_SESSION_ID = "main"` instead of a random uuid (the frontend never persisted `session_id` across reloads, so every page load silently started a fresh, history-less session before this). No multi-conversation UI exists, so one ongoing relationship matches what's actually there.

Rolling summarization in `agent.py`: once 10+ messages have aged past `memory.get_history`'s most-recent-20 window, `_maybe_summarize()` folds them into a short standing summary (`summary` table in `memory.py`, tracked via a `last_summarized_id` cursor so the same messages never get re-summarized) via a plain completion call with no `tools` — sidesteps the local-model tool-calling flakiness documented in `HANDOFF.md`. The summary is replayed in the system prompt alongside facts (`_build_system_prompt`), so the prompt sent to the model stays bounded no matter how long the conversation runs — only the raw DB log keeps growing.

`memory.export_memory_md()` writes `backend/memory.md` (gitignored) — an auto-regenerated, human-readable dump of current facts + the rolling summary, called every time the system prompt is built. SQLite stays the actual source of truth; this is purely a window into it, not something Jarvis reads back.

## Message lineage and branching (VISION.md Milestone BG)

Conversation history is a tree, not a log. `conversations.parent_id` is explicit
lineage — each message points at the message it follows (NULL = conversation
root) — and `sessions.active_leaf_id` marks the tip of the branch currently on
screen. **History ordering:** the visible transcript (and the LLM context) is
the parent chain from the active leaf back to the root, ordered by id ascending
— a parent is always older than its children, so id order along the path is
turn order. `save_message` chains onto the active leaf by default and always
makes the new message the leaf (writing IS switching to that branch); an
explicit `parent_id` forks instead. **Migration:** on first startup, pre-BG rows
get `parent_id` backfilled as the previous row in their session and each
session's leaf set to its newest message — every old transcript becomes one
linear chain, byte-identical behavior until something actually forks it.

Forks come from three endpoints (all in `main.py`): `POST /chat/retry`
(regenerate a reply — `agent.stream_retry` anchors the leaf at the user message
and the fresh reply saves as a sibling of the original), `POST /chat/edit`
(edit-and-resend — the new user message saves under the edited message's
parent via `stream_chat(parent_id=...)`), and `POST /chat/branch` (switch the
active path — descends from the clicked sibling taking the newest child at each
step). Nothing is ever deleted or overwritten; abandoned branches just leave
the path. `GET /chat/history` returns `id` + `siblings` (all ids sharing a
message's parent) so the UI renders ‹ n/m › controls. Turn anchoring plus
`agent._TURN_LOCK` is what keeps assistant replies attached to the right
parent — every turn starts by making its user message (or retry anchor) the
active leaf, and the lock stops anything else moving it mid-turn.

Deliberately NOT path-aware: `get_messages_since`, i.e. the rolling summarizer
and sleep-memory extraction. Both are cursor-based lossy digests over raw table
order; folding abandoned-branch content in is harmless, while a path-aware
cursor would skip or double-count messages on branch switches. Interrupted
replies keep the existing `" [interrupted]"` storage marker (shared with the
voice barge-in path); the frontend strips it for display and shows a status
badge + Retry instead.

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

## Sleep-time memory consolidation (VISION.md Milestone AF)

Letta's "sleep-time compute" pattern: memory maintenance runs only when Jarvis is **idle**, so a minutes-long CPU completion costs nothing the user notices. `_maybe_summarize` stays the hot-path appender; `backend/sleep_memory.py` is the idle-time janitor — three plain no-tools completion passes (the `_maybe_summarize` trick, sidestepping local-model tool flakiness):

- **`consolidate_facts`** — the model returns the FULL revised fact set as JSON plus a `changes` list. Conservative bias, enforced in code, not just the prompt: an empty result, a shrink below half, or a no-op is rejected outright; every applied merge is written to the **audit log** (`memory_consolidation` / `background`) so nothing is ever silently deleted — and Milestone I's daily snapshots are the recovery path regardless.
- **`rewrite_summary`** — rewrites the rolling summary for coherence (the hot-path summarizer only ever appends). Skips summaries under 400 chars; rejects an empty or >1.5× ballooned rewrite; **never moves `last_summarized_id`** (rewriting content is orthogonal to what's been folded in).
- **`extract_facts`** — mines conversation the user never explicitly asked to save for durable personal facts, telling the model the existing keys so it doesn't repeat them; existing keys are also never overwritten in code. Cursor-tracked in the new **`sleep_state`** table (persistent, unlike the in-process fingerprints) and advanced after every attempt — a missed fact is cheaper than duplicate-fact churn from re-mining.

**Idleness** comes from `agent.last_activity()` — a monotonic clock touched at every `stream_chat` entry, every `_stream_rounds` round, `resolve_approval`, and every autonomous-task round, so a minutes-long CPU turn keeps refreshing it and a running background task counts as activity. `run_pass` re-checks idleness **between** sub-passes, so a chat that starts mid-pass stops further work. Fingerprint gates (facts JSON, summary text — in-process, recorded after every *attempt* including rejections/parse failures) make unchanged inputs a free no-op and stop a failing prompt from burning a completion every check interval.

**Config:** `SLEEP_MEMORY_ENABLED` (default OFF per the loop precedent, `restart_required`) + `SLEEP_MEMORY_IDLE_MINUTES` (default 30, read per-iteration). Started from `main.py`'s lifespan like the briefing/backup loops; Settings has a "Sleep-time memory" section. A `no_sleep_memory_loop` autouse fixture mirrors `no_local_voice` (same lifespan-under-real-settings leak).

**Tests:** `tests/test_sleep_memory.py` — merge+audit, suspicious-shrink rejection, unchanged-facts never re-pay a completion, summary rewrite preserves the cursor, short summary skipped, extraction saves new facts / never overwrites / advances the cursor / never re-mines, no pass while active, pass runs when idle.

## Heartbeat loop (VISION.md Milestone AG)

OpenClaw's signature proactivity pattern: a periodic agent turn that reads a small standing checklist and decides **for itself** whether anything needs attention — open-ended "notice things", vs. briefings (fixed shape) and conditional reminders (single YES/NO condition each). `backend/heartbeat.py`, off by default (`HEARTBEAT_ENABLED`, `restart_required`) with `HEARTBEAT_INTERVAL_MINUTES` (default 30, read per cycle — live).

- **The checklist is a normal note** titled `heartbeat checklist` (case-insensitive lookup) — editable via chat with the existing note tools, stored/backed up with everything else. No note (or an empty one) = the loop idles (the idle-until-configured convention).
- **The turn is a dedicated mini tool loop** (the `evaluate_condition`/`_autonomous_task_loop` shape), NOT `agent.chat()` — it must never write conversation history. Offers only ungated tools (a background check can never sit blocked on an approval prompt); hallucinated gated calls are refused; Milestone AI's taint gate applies in refuse mode with `blocked-taint` audit entries. Round budget 6; exhaustion = OK (never alert on uncertainty, the `evaluate_condition` precedent).
- **Sentinel:** the prompt ends with "reply with exactly HEARTBEAT_OK" and the check is by **containment** (local models are sloppy about exact single-token replies). OK → dropped silently, zero rows anywhere.
- **Alerts ride the monitor precedent** — a due-now reminder + `events.notify()` (the same path the screen/system monitors use), so delivery to the HUD, display devices, and Telegram needed zero new event plumbing. (VISION's sketch said "alert-type event"; the reminder path *is* the wired alert mechanism — deliberate deviation.)
- **Deliberately does not touch `agent.touch_activity()`:** a heartbeat interval ≤ the sleep-memory idle threshold would otherwise keep Milestone AF permanently "active". Two background loops occasionally sharing one Ollama just queue — harmless.

**Tests:** `tests/test_heartbeat.py` — no-note idles, OK dropped (no reminders, no history), alert creates the due reminder (no history), tool-use round-trip, gated-hallucination refused (no `_PENDING`), taint-gate refusal audited, round exhaustion doesn't alert.

## Recurring scheduled tasks (VISION.md Milestone Z)

Cron for `run_task` — "every Friday, summarize my week's spending." Briefings are fixed-shape and reminders are one-shot; a schedule is a prompt plus a simple recurrence that runs as an autonomous background task on a cadence. `backend/schedules.py` + the `scheduled_tasks` table (`id, prompt, schedule, next_run_at, enabled, created_at`).

**Recurrence format is deliberately not cron:** `daily@HH:MM` or `weekly@day@HH:MM` (day = mon..sun, 24-hour). `next_run()` computes the next occurrence as a local ISO string — the `reminders.fire_at` convention, lexicographically comparable in SQL. Malformed specs raise a user-facing ValueError that the `schedule_task` tool returns as the reply (no row created).

**The loop** (`schedules.run()`, always-on lifespan task in main.py — no config flag, since no rows means one cheap SELECT per 60s tick) fetches due enabled schedules and, for each, **advances `next_run_at` BEFORE launching** — a crash or a task outliving the tick can never double-fire an occurrence. Launching goes through `agent.launch_task()` (extracted from the `run_task` inline branch — both callers share it), so every occurrence gets `_autonomous_task_loop`'s full posture for free: ungated tools only, gated hallucinations refused, taint gate in refuse mode, `task_timeout_seconds`, and every outcome landing as a `task_result` row → event → HUD/display devices/Telegram (and spoken via Milestone AJ where enabled).

**Creation is chat-only, gated hard:** the `schedule_task(prompt, schedule)` tool is **approval-gated AND remote-blocked** — a schedule mints future autonomous runs, so it inherits `run_task`'s Milestone R posture (pinned in `test_tool_gating.py`'s `_MUST_BLOCK_REMOTE` floor). Tool group `schedules` (keywords: schedule/scheduled/recurring/daily/weekly). **Management is Settings-only:** `schedules_api.py` (GET list / PUT enabled / DELETE, auth on every route) behind a "Scheduled tasks" panel with Pause/Resume/Delete — deliberately no chat tool for list/delete, per the VISION.md spec.

**Tests:** `tests/test_schedules.py` — recurrence math (later-today, rolls-tomorrow, weekly wrap, malformed specs), tool creates normalized row / rejects bad spec without a row, due schedule launches once and advances (second tick no-op), disabled schedule doesn't fire, API round-trip + auth. Gating comes free from the ToolDef-derived parametrized invariants.

## Semantic memory (VISION.md Milestone AB)

Keyword search (Phase 23) can't answer "what did that PDF say about X" or find a note whose wording differs from the query. Semantic memory adds meaning-based recall over the text the user already stores — **notes, facts, and read documents** — behind `SEMANTIC_MEMORY_ENABLED` (off by default; needs the embedding model pulled).

**No sqlite-vec — a deliberate simplification.** At single-user scale (hundreds of vectors) a numpy brute-force cosine is ~1ms, so a native ANN extension and its PyInstaller bundling buy nothing. `backend/embeddings.py` embeds via litellm/Ollama `aembedding` (`nomic-embed-text`, CPU-fine) and ranks with plain cosine; `backend/semantic.py` stores each vector as a float32 BLOB in the `semantic_memory` table keyed `(kind, ref)` (kind ∈ note|fact|document) in the one SQLite file — Milestone I backups still cover everything, no vector-DB service.

**Kept in sync automatically:** guarded hooks in `memory.py` index a note/fact on write and drop it on delete; `read_document` indexes what it read; a `recall_memory` **core tool** searches all three by meaning. Enabling the flag runs an idempotent startup `backfill()` that catches up notes/facts saved while it was off (already-indexed refs are skipped, so later startups embed nothing). `embedding_model` is pulled through the existing Ollama installer.

**Everything degrades to a no-op** when the flag is off or the model is missing (embeddings return None, recall returns a friendly "enable it" message), so keyword search and the rest of memory are byte-identical when off. **Deferred:** hybridizing `search_files` (keyword path untouched) and scene-memory indexing (waits on Milestone D). Tests: `test_semantic.py` (cosine ranking, flag-gated index/search/drop, write hooks, backfill idempotence, recall formatting) over a fake embedder — model-free.

## Memory viewer/editor (VISION.md Milestone AV)

The Settings **Memory** tab shows — and edits — what Jarvis remembers: facts, the rolling summary, notes, and contacts. `backend/memory_api.py` (the `schedules_api.py` shape, auth on every route): `GET /memory` returns all four kinds in one payload; `PUT`/`DELETE` per kind, with keys/titles/names in the JSON body or query params (they're arbitrary user strings — never path segments). The summary `PUT` is a content-only rewrite that preserves `last_summarized_id` (the sleep-memory `rewrite_summary` rule). Semantic index stays in sync for free — the `memory.py` write/delete hooks handle it. Creation deliberately stays chat-driven (the Milestone Z creation/management split): no add forms, no delete confirmations (daily backups are the net), no audit rows (the audit log tracks *tool* calls, not an authed human in Settings). Tests: `tests/test_memory_api.py`.
