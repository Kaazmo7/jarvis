# Build phases

> Split out of CLAUDE.md — detailed reference for this subsystem. Content preserved verbatim from the original phase/milestone notes.

## Build phases

| Phase | What | Status |
|---|---|---|
| 1a | Repo + structure + config + auth | Done |
| 1b | `/chat` endpoint — LLM responds via LiteLLM | Done |
| 1c | Memory — SQLite facts + history | Done |
| 1d | Web search tool (DuckDuckGo) | Done |
| 1e | Next.js chat UI | Done |
| 2 | Email — Gmail done; ProtonMail pending Bridge setup | In progress |
| 3 | Computer control — code/shell/file/app tools with approval gating | Done |
| 4 | Voice — local Whisper STT + local Piper TTS, push-to-talk | Done |
| 5 | Remote access | Done as VISION.md Milestone C — Cloudflare Tunnel at jarvis.m4tthew.org, see `docs/remote-access.md` |
| 6 | Desktop app — Electron + PyInstaller, real Windows installer | Done |
| 7 | Memory & personality upgrade — conversation summarization, defined persona | Done |
| 8 | PWA wrapper — installable app-like UI on the existing Next.js frontend | Done via Milestone C — manifest + icons, installable from the phone |
| 9 | Proactive reminders/scheduling — Jarvis can notify unprompted | Done |
| 10 | Always-listening voice — wake-word ("hey jarvis"), continuous capture | Done |
| 11 | Custom "Jarvis"-only wake word (no "hey") — needs training a model from scratch | In progress — base model trained + evaluated (89% recall, 41/hour false-accepts on real speech, as expected before the verifier step); blocked on the user recording their own voice for the personal verifier model. See VISION.md's Phase 11 section and `backend/wakeword_training/`. |
| 12 | UI redesign (HUD/sci-fi theme) + per-message tool-use transparency | Done |
| 13 | Always-on background service — system tray + autostart | Done |
| 14 | Automated test suite (backend, pytest) | Done |
| 15 | Calendar integration (CalDAV) — self-hosted Radicale, subscribable by local apps | Done |
| 16 | Vision/multimodal input (image upload in chat) | Done |
| 17 | Browser-level tool — fetch + read a specific page | Done |
| 18 | Task/todo management — structured to-do list, separate from time-triggered reminders | Done |
| 19 | Notes system — longer-form titled notes (meeting notes, ideas, reference material) | Done |
| 20 | Contacts — structured people records (name, email, relationship, notes) | Done |
| 21 | Better voice — Kokoro TTS replacing Piper (higher quality, still fully local/open-source) | Done |
| 22 | Screen monitoring — periodic screenshots analyzed by vision model, condition-based alerts | Done |
| 23 | Local file search / document Q&A — keyword or embedding-based search across local files | Done |
| 24 | Browser automation — Playwright click/fill/submit, approval-gated (beyond Phase 17 read-only) | Done |
| 25 | JARVIS holographic avatar — animated canvas orb, state-aware rings/waveform, two-column layout | Done |
| 26 | Bug fixes & cleanup — `_MAX_ROUNDS=6`, config defaults, dep hygiene, wake word config | Done |
| 27 | `delete_task` — permanently remove tasks by ID (only `complete_task` exists today) | Done |
| 28 | Debounce `export_memory_md` — move disk write off the `/chat` hot path | Done |
| 29 | LLM streaming — SSE `/chat/stream` endpoint + token-by-token frontend rendering | Done |
| 30 | Weather — current conditions + forecast via Open-Meteo (free, no API key) | Done |
| 31 | Spotify control — play/pause/skip/volume/now-playing via Spotify Web API | Done — needs one-time app registration + `tools/spotify_auth.py` run |
| 32 | GitHub integration — list PRs/issues, PR summaries, create issues | Done — needs `GITHUB_TOKEN` in `.env` for use via chat |
| 33 | System monitoring — CPU/RAM/disk/process stats + condition-based alerts | Done |
| 34 | Scheduled briefings — proactive daily summary (calendar + tasks + email + weather) | Done — off by default, enable via `BRIEFING_ENABLED` |
| 35 | Conditional reminders — weather/condition-triggered ("remind me if it rains tomorrow") | Done |
| 36 | Clipboard integration — read/summarize current clipboard contents | Done |
| 37 | Finance tracking — bank/card transaction import, spending summaries by category | Done |
| 38 | Messaging platforms — Discord send (bot token via REST); other platforms opt-in later | Done — needs `DISCORD_BOT_TOKEN` in Settings for use via chat |
| 39 | Image generation — local Stable Diffusion (sd-turbo), GPU-ready with CPU fallback, inline in chat | Done |
| 40 | Multi-step autonomous tasks — `run_task` background sub-agent (ungated tools only), results via polling | Done |
| 41 | Settings tab + first-run onboarding wizard — in-app config editing, one-click installers, in-app Spotify OAuth | Done |
| 42 | Telegram bridge — two-way messaging channel (long polling, remote-origin security posture) | Done — VISION.md Milestone W; needs `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID` in Settings for live use |
| 43 | Voice follow-up window — multi-turn voice without repeating the wake word | Done — VISION.md Milestone X; off by default, enable via `FOLLOWUP_WINDOW_SECONDS` |
| 44 | Voice timers — set_timer/cancel_timer/list_timers, chime via `speak`, countdown pill | Done — VISION.md Milestone Y |
| 45 | Recurring scheduled tasks — cron-style schedules that launch `run_task` prompts | Done — VISION.md Milestone Z |
| 46 | MCP client — map external MCP servers' tools into the registry | Planned (GPU-gated, after Milestone P) — VISION.md Milestone AA |
| 47 | Semantic memory — local Ollama embeddings over notes/facts/documents, brute-force cosine recall | Done — VISION.md Milestone AB; `backend/semantic.py` + `embeddings.py`, `recall_memory` tool, `SEMANTIC_MEMORY_ENABLED` off by default (no sqlite-vec — numpy cosine at single-user scale) |
| 48 | Onboarding overhaul — guided brain choice with live validation, per-integration Test buttons, Telegram pairing, voice check, security step, setup health panel | Done — VISION.md Milestone AC |
| 49 | One-file setup.exe — OpenClaw-style install→deps→autostart→wizard path; absorbs the V-item2 installer rebuild; depends on AC | Done — VISION.md Milestone AD; `desktop/build-installer.ps1`, torch excluded by default |
| 50 | Ollama efficiency quick wins — `keep_alive` + cache-stable system-prompt ordering | Done — VISION.md Milestone AE |
| 51 | Sleep-time memory consolidation — idle-loop fact dedupe, summary rewrite, unsaved-fact extraction | Done — VISION.md Milestone AF; off by default, enable via `SLEEP_MEMORY_ENABLED` |
| 52 | Heartbeat loop — periodic open-ended "anything need attention?" agent turn, silent-OK sentinel | Done — VISION.md Milestone AG; off by default, enable via `HEARTBEAT_ENABLED` + a note titled "heartbeat checklist" |
| 53 | Skills library — markdown procedural memory, agent-authored skills, approval-gated writes | Done — VISION.md Milestone AH; `backend/skills.py`, `skills/` dir, `read_skill`/`list_skills`/`write_skill` (write approval-gated + remote-blocked) |
| 54 | read_page exfiltration taint gate — approval on URL fetches once untrusted content enters a turn | Done — VISION.md Milestone AI |
| 55 | Spoken proactive announcements — reminders/briefings/timers speak on idle speaker devices | Done — VISION.md Milestone AJ; off by default, enable via `ANNOUNCE_ENABLED` |
| 56 | On-satellite wake word — openwakeword on the Pi, stream only after detection, kills the single-mic constraint | Done — VISION.md Milestone AK; `hello.wakeword="local"`, inbound `{type:wake}` barge-in, `LOCAL_WAKEWORD` on satellite |
| 57 | Webhook ingress — POST /hooks/{name} with per-hook tokens, heartbeat-style contained agent turn | Done — VISION.md Milestone AL; `webhooks` table, taint starts closed, AG-style delivery |
| 58 | Streaming STT + early endpointing — transcribe while capturing; measure-first, pairs with Milestone P | Measured, parked until P (3.77x CPU cost, no accuracy gain) — VISION.md Milestone AM |
| 59 | Durable background tasks — `running_tasks` table + startup sweep, restart-visible run_task | Done — VISION.md Milestone AN; no auto-relaunch / no checkpointing (crash visibility only) |
| 60 | LLM metrics + tool-selection eval harness — `llm.py` wrapper (latency/tokens/retry) + `evals/` live-model CLI | Done — VISION.md Milestone AO; `GET /metrics/llm` + Settings panel, `python evals/run_evals.py` |
| 61 | Contained code execution — `CODE_SANDBOX=docker` tier for run_code python (network-none container) | Done — VISION.md Milestone AP; off by default, minimal child env always, powershell/run_shell stay host |
| 62 | Update path for the installed app — version stamping, manifest check + notify, in-place NSIS upgrade | Steps 1–2 done — version surfacing (`backend/version.py`) + daily manifest check/notify (`backend/update_check.py`, `/health` `update` object + Settings link); full electron-updater (step 3) deferred — VISION.md Milestone AQ, release ops in `docs/ops.md` |
| 63 | Secrets at rest — DPAPI keyring for secret-classed `.env` fields, sentinel + fallback reads | Done — VISION.md Milestone AR; `backend/secrets_store.py`, `SECRETS_IN_KEYRING` off by default, keyring-aware `write_env_values` + Settings resolver + startup migration |
| 64 | Agent self-planning — `update_plan` checklist tool for the run_task loop (the TodoWrite pattern) | Done — VISION.md Milestone AS; measure-first, `task_planning_enabled` off by default, `python evals/run_task_planning_evals.py` for the off/on delta |
| 65 | Message management — type-ahead queue, interactive-turn lock, stop button (the Claude Code pattern) | Done — VISION.md Milestone AU; `_TURN_LOCK` in agent.py, HUD type-ahead queue + stop, `[interrupted]` partial saves |
| 66 | Memory viewer — Settings Memory tab (facts/summary/notes/contacts, view+edit+delete) | Done — VISION.md Milestone AV; `backend/memory_api.py` + Settings Memory tab, creation stays chat-driven |
| 67 | Slash commands — HUD `/` menu, built-ins (/help /clear /settings) + /skill-slug expansion | Done — VISION.md Milestone AW; `GET /skills` route, `lib/slashCommands.ts`, backend skill expansion in the chat path |
| 68 | HUD redesign — Codex-style app shell: sidebar, welcome cards, rounded composer, calm zinc theme (visual only) | Done — VISION.md Milestone AX; AX1 `7a90a71` = tokens + chat shell + login, AX2 `d09d869` = settings/setup markup pass |
| 69 | Activity and status center — persistent inbox, running-task state, live tool status, accessible toasts | Done — VISION.md Milestone AY; capped `activity_items` table, `/activity` routes, `activity_created`/`task_started`/`tool_start` events, sidebar drawer + toasts; no task cancellation or plan internals |
| 70 | Scheduled (upcoming) panel — forward-looking sibling of AY: reminders + recurring tasks + active timers | Done — VISION.md Milestone AZ; aggregated `GET /scheduled`, `DELETE /reminders/{id}`, `tools.timers.active_timers()`, reuses `/schedules` routes; sidebar drawer with cancel/pause/delete; no new creation UI |
| 71 | Conversation history in sidebar — sessioned, named, resumable threads (Codex "Projects") | Done — VISION.md Milestone BA; `sessions` table (main seeded "General"), `GET /sessions`, session-aware `/chat/history`, `_maybe_title` auto-naming, sidebar Recent list + New chat + click-to-resume; no delete/rename, no per-thread settings |
| 72 | Composer context chips — active model/provider, connection origin, approval-mode above the input | Done — VISION.md Milestone BB; `/setup/status` runtime context + passive Model/Origin/Approvals chips; no switching or toggles |
| 73 | Chat readability and composer ergonomics — Markdown/code rendering, copy, multiline input, paste/drop images, mobile safe areas | Done — VISION.md Milestone BC; frontend `2916420`, single-image API unchanged; manual browser smoke pending |
| 74 | Unified shell and accessibility — persistent Settings shell, shared dialogs/drawers, mobile focus/scroll behavior | Done — VISION.md Milestone BD; shared `Overlay` primitive + `useShellSurfaces` hook, Settings in the app shell, `usePathname` nav, skip-to-main, `:focus-visible`, 44px targets |
| 75 | Conversation management — rename/delete/search/date grouping with permanent `main` session | Done — VISION.md Milestone BE; `PATCH`/`DELETE /sessions/{id}` + `GET /sessions?q=` search, grouped Recent with inline rename, confirm + undo delete; `main` renameable only |
| 76 | Settings and onboarding simplification — searchable URL-backed tabs, dirty guard, required-vs-optional setup | Done — VISION.md Milestone BF; URL tabs + search, guarded save bar, unified restart summary, two-outcome onboarding + resumable optional checklist |
| 77 | Message-level controls and branches — retry, edit/resend, lineage-backed branching, interrupted actions | Done — VISION.md Milestone BG; `conversations.parent_id` + `sessions.active_leaf_id` lineage (backfill migration), `/chat/retry`+`/chat/edit`+`/chat/branch`, sibling ‹ n/m › controls, interrupted badge + Retry; summarizer stays raw-order (docs/memory.md) |
| 78 | Zero-LLM quick commands + custom voice phrases — instant timer/lights actions and Settings-defined trigger phrases, no model round-trip, typed or spoken | Done — VISION.md Milestone BO; `backend/quick_commands.py` hooked into `agent.stream_chat`, `tools.homeassistant.find_and_control`, `memory.custom_phrases` + `phrases_api.py`, Settings → Automation "Custom phrases" panel |
