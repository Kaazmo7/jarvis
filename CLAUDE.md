# CLAUDE.md

Guidance for Claude Code in this repo. Detailed subsystem docs live in `docs/` — read only as needed (index below).

## Project overview

Jarvis is a personal AI agent — agentic (takes real actions), persistent memory, accessible from any device. Not a chatbot.

- **Backend:** FastAPI + Python 3.12, LiteLLM (swap provider via `LLM_PROVIDER`; local Ollama preferred), SQLite (facts + history, no vector store)
- **Frontend:** Next.js App Router, TypeScript, static export (`frontend/out/`) served by the backend
- **Auth:** JWT, single-user via `.env`
- **Voice:** fully local — faster-whisper STT, Kokoro TTS, openwakeword ("hey jarvis")

## Running

```bash
cd backend && source .venv/bin/activate   # Windows: .venv\Scripts\activate
uvicorn main:app --reload        # dev (http://localhost:8000)
python run_packaged.py           # production run (no reload)
cd frontend && npm run build     # rebuild static export after frontend changes
cd backend && pytest             # run before every commit; ~25s (CI re-runs it on push)
cd frontend && npm test          # vitest — pure-logic frontend tests
```

## Architecture

`backend/`: `main.py` (app, routes, lifespan loops) · `config.py` (all env vars — single source of truth) · `auth.py` (JWT) · `agent.py` (LLM calls + tool loop) · `llm.py` (completion wrapper — every `litellm.acompletion` routes here for metrics + one-shot retry) · `memory.py` (SQLite) · `voice.py` (STT/TTS/wake word) · `device.py` (`/device` WebSocket protocol) · `events.py` (pub/sub) · `telegram.py` (Telegram bridge — remote origin, long polling) · `workspace.py` (Milestone BH workspace panels: `/workspace/*` terminal/browser/diff APIs + session edit capture) · `tools/` (TOOLS registry — register tools in `__init__.py`). Also: `frontend/app/` (UI), `satellite/` (standalone Pi voice client), `desktop/` (Electron).

## Hard rules

- Backend binds **localhost-only, permanently** — the cloudflared tunnel (`jarvis.m4tthew.org`) is the sole ingress. Never add `--host 0.0.0.0`.
- Secrets live in `.env` (gitignored), never committed or logged. All `.env` writes go through `envfile.write_env_values()`; user-editable settings need a `_FIELDS` entry in `setup_api.py`.
- JWT auth on every route except `/health`, `/auth/login`, and `/hooks/{name}` (the last authenticates with its own per-hook bearer token — Milestone AL webhook ingress).
- Host-mutating tools are approval-gated (`_APPROVAL_REQUIRED` in `agent.py`); remote origins (tunnel AND the Telegram bridge) additionally hard-block shell/file/surveillance tools (`_REMOTE_BLOCKED`).
- New agent tools: one `ToolDef` entry in `backend/tool_registry.py` (schema, usage text, group, gating flags) + the implementation in `tools/__init__.py`'s TOOLS dict or an inline `_run_tool` branch — `agent.py`'s `_TOOLS`/`_APPROVAL_REQUIRED`/etc. are derived views.
- Commit each finished feature to main; message says what + why; **no co-authored-by lines**. Parent-dir CLAUDE.md behavioral guidelines (think before coding, simplicity first, surgical changes) apply throughout.

## Docs index — read when touching the area

| Doc | Covers |
|---|---|
| `docs/phases.md` | Build-phase table (what exists, status) |
| `docs/agent.md` | Provider switching, approval-gating state machine, vision/multimodal, tool-selection gating |
| `docs/tools.md` | Email, browser tools, screen monitoring, file search, browser automation, Home Assistant, zero-LLM quick commands + custom voice phrases |
| `docs/voice.md` | STT/TTS, wake word, native local voice loop, streaming + barge-in |
| `docs/device-protocol.md` | `/events` → `/device` WebSocket protocol, satellites, device tokens |
| `docs/remote-access.md` | Cloudflare Tunnel, single-origin design, PWA, Telegram bridge |
| `docs/desktop.md` | Electron + PyInstaller packaging (collect-all flags!), tray service |
| `docs/memory.md` | Rolling summarization, reminders, DB backups |
| `docs/frontend.md` | HUD theme, tool badges, holographic orb |
| `docs/security.md` | Security rules, remote restrictions, audit log, 2FA, approval-gated email |
| `docs/testing.md` | Pytest fixtures/conventions and known caveats |
| `docs/settings.md` | Settings/setup API conventions (`_FIELDS`, installers, OAuth) |
| `docs/ops.md` | Startup/boot chain, the process supervisor (health-restart watchdog), per-OS autostart |
| `docs/releasing.md` | Shipping an update: version bump → build → GitHub Release → manifest deploy (Milestone AQ), with gotchas |
| `docs/installing.md` | End-user install guide (download → run → first-run `admin`/`changeme` → wizard); linked from README |
| `docs/lite-state.md` | **Jarvis Lite** (`lite/`, `desktop-lite/`): separate NVIDIA-based Windows app with plugins. Current state, plugin→chat contract, Google setup, gaps. Read first for any Lite work |

Also at repo root: `VISION.md` (roadmap/milestones), `REMOTE_SETUP.md` (tunnel ops), `HANDOFF.md` (known issues, e.g. local-model tool-call flakiness).
