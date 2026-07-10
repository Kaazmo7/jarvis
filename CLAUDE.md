# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project overview

Jarvis is a personal AI agent — agentic (takes real actions), persistent memory, accessible from any device. Not a chatbot.

## Stack

- **Backend:** FastAPI + Python 3.12, LiteLLM (multi-provider LLM abstraction), SQLite (memory — facts + conversation history, no vector store)
- **Frontend:** Next.js (App Router), TypeScript — initialized in Phase 1e
- **Auth:** JWT (Bearer tokens), single-user via `.env` credentials
- **LLM:** LiteLLM abstraction — swap provider by changing `LLM_PROVIDER` in `.env`
- **Local models:** Ollama (preferred over vLLM for single-user personal use)

## Running the backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp ../.env.sample ../.env        # then fill in values
uvicorn main:app --reload       # dev loop
python run_packaged.py          # production run (no reload) — Milestone C
```

Backend runs at `http://localhost:8000`. Docs at `http://localhost:8000/docs`.
Since Milestone C the backend also serves the frontend's static export at
`http://localhost:8000/` (`next dev` is only needed when iterating on frontend
code — rebuild with `cd frontend && npm run build` otherwise).

Generate a JWT secret: `openssl rand -hex 32`

## Key architecture

```
backend/
├── main.py       # FastAPI app, CORS, rate limiting, /chat endpoint
├── config.py     # All env vars loaded here — single source of truth
├── auth.py       # JWT login (/auth/login) + get_current_user dependency
├── agent.py      # LiteLLM calls + tool routing
├── memory.py     # SQLite facts + conversation history (Phase 1c)
├── voice.py      # Local Whisper STT + Piper TTS (Phase 4)
└── tools/
    ├── __init__.py   # TOOLS registry dict — register tools here
    ├── search.py     # DuckDuckGo web search via ddgs package (Phase 1d)
    ├── computer.py   # App/file control (Phase 3)
    └── email/        # Email provider abstraction — Gmail implemented (Phase 2)
```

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
| 5 | Remote access | Done as VISION.md Milestone C — Cloudflare Tunnel at jarvis.m4tthew.org, see below |
| 6 | Desktop app — Electron + PyInstaller, real Windows installer | Done |
| 7 | Memory & personality upgrade — conversation summarization, defined persona | Done |
| 8 | PWA wrapper — installable app-like UI on the existing Next.js frontend | Done via Milestone C — manifest + icons, installable from the phone |
| 9 | Proactive reminders/scheduling — Jarvis can notify unprompted | Done |
| 10 | Always-listening voice — wake-word ("hey jarvis"), continuous capture | Done |
| 11 | Custom "Jarvis"-only wake word (no "hey") — needs training a model from scratch | Later |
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

## Security rules

- All secrets in `.env` — never commit it (it's gitignored)
- JWT auth required on every route except `/health` and `/auth/login`
- Email auth via app passwords / Bridge passwords only — stored in `.env`, never the real account password, never logged or committed
- Code execution (Phase 3): isolated subprocess with hard timeout
- `CORS_ORIGINS` in `.env` — only add origins you control
- Before exposing to the network: set a strong `JWT_SECRET` and `JARVIS_PASSWORD`

## LLM provider switching

LiteLLM maps `LLM_PROVIDER` to the right model automatically:

| `LLM_PROVIDER` | Model used | Key needed |
|---|---|---|
| `claude` | claude-sonnet-4-6 | `ANTHROPIC_API_KEY` |
| `openai` | gpt-4o | `OPENAI_API_KEY` |
| `gemini` | gemini-1.5-pro | `GOOGLE_API_KEY` |
| `ollama` | value of `OLLAMA_MODEL` | none (local) |

`setup_llm()` in `agent.py` is called at app startup and pushes API keys into the environment so LiteLLM picks them up automatically.

## Email provider pattern (Phase 2)

Abstract base class `EmailProvider` in `tools/email/base.py`. Each provider implements:
`list_inbox()`, `read_email()`, `draft()`, `send()`.
`tools/email/gmail.py` is the Gmail implementation (stdlib imaplib/smtplib, app password auth).
`tools/email/__init__.py` builds the active provider from config and exposes async tool wrappers — agent never touches provider-specific code.

## Approval gating (Phase 3)

`run_code`, `run_shell`, `write_file`, and `open_app` execute/mutate the host, so they pause for explicit user approval before running (like Claude Code's permission prompts) — `read_file`/`list_dir` are read-only and auto-run. `agent.py`'s tool-call loop is a resumable state machine (`_ChatState`, `_PendingApproval`, in-memory like the Gmail draft store) so a `/chat` request can pause mid-round on a risky call and resume from `POST /chat/approve`.

## Voice (Phase 4)

`backend/voice.py` wraps `faster-whisper` (STT, `base` model) and `kokoro-onnx` (TTS, `bm_george` British male voice — falls back to `piper-tts` if Kokoro model files aren't downloaded) — both run fully locally, no account or API key, replacing the originally-planned ElevenLabs TTS which would have needed one. Exposed via `POST /voice/transcribe` (multipart audio → text) and `POST /voice/speak` (text → WAV bytes), not as agent tools — voice is UI-level input/output, not something the model decides to invoke. Push-to-talk only: the frontend mic button fills the chat input rather than auto-sending, and replies are read aloud on demand via a "play" link rather than auto-playing. The Piper voice model (`backend/voice_models/`, gitignored) is a one-time manual download, same convention as `ollama pull`:
```
cd backend
python -m piper.download_voices --data-dir voice_models en_US-lessac-medium
```

## Remote access (Phase 5 / VISION.md Milestone C — Cloudflare Tunnel)

**Decision history:** Tailscale + `tailscale serve` was decided first (2026-07-08, explicitly with the user), then **revised the next day at the user's request to a public Cloudflare Tunnel at `https://jarvis.m4tthew.org`** — Tailscale's per-device app-install/sign-in was exactly the ceremony they didn't want, and the m4tthew.org zone was already on their Cloudflare account. The accepted trade-off, made informed: the JWT password is now the only gate in front of a shell-capable backend (mitigations below became mandatory), and TLS terminates at Cloudflare's edge (mic audio is plaintext there). Full setup/operations guide: **`REMOTE_SETUP.md`** at the repo root.

**Single-origin architecture** (unchanged by the pivot — it was built origin-agnostic) — `main.py` ends with a catch-all GET route serving the frontend's static export (`frontend/out/`, module constant `_FRONTEND_OUT` with the same `sys.frozen` fallback as `config.py`). Resolution mirrors `desktop/main.js`: exact file → `path + ".html"` (the export emits `login.html` etc.) → `404.html`, with a traversal guard. Consequences, all deliberate:
- **The backend keeps its localhost-only bind permanently** — `cloudflared` dials out from the same machine and is the only ingress. `--host 0.0.0.0` is never needed; don't add it.
- **No remote CORS entry** — remote requests are same-origin (frontend and API on one origin), so CORS never applies to them. `http://localhost:3000` stays in `CORS_ORIGINS` for `next dev`/Electron only.
- `apiBase()` (`frontend/lib/api.ts`) returns `window.location.origin` except on port 3000 (dev/Electron → `hostname:8000`). The `/device` URL derives from it, so `https://jarvis.m4tthew.org` becomes `wss://jarvis.m4tthew.org` automatically.

**Cloudflare's ~100s quiet-connection timeout vs. minutes-long silent chat rounds** — handled by library defaults, no code: `sse_starlette`'s `EventSourceResponse` pings every 15s (`/chat/stream` doesn't override it) and uvicorn's websockets implementation protocol-pings every 20s (`ws_ping_interval` default, `websockets` package installed). If a proxied stream is ever observed dropping mid-round, the fallback is a periodic `{"type":"ping"}` send in `device.py` under the per-connection lock — don't add it preemptively.

**Hardening that landed with this:** `/auth/login` is rate-limited **5/minute** — it was the only unlimited endpoint and is now the public brute-force surface. The shared slowapi limiter moved to `backend/ratelimit.py` and keys on **`CF-Connecting-IP`** (falling back to remote address) because behind cloudflared every request reaches uvicorn from 127.0.0.1, which would collapse all buckets into one. Production run is `python run_packaged.py` (uvicorn, no `--reload`, 127.0.0.1:8000); `ACCESS_TOKEN_EXPIRE_MINUTES=43200` (30 days) in `.env`; strong secrets via the existing Settings → secure-credentials flow (`POST /setup/secure`) — **mandatory before the DNS record exists**, and rotating the password there also rotates the JWT secret, logging out every device.

**Accepted notes:** `/docs`/`/openapi.json` are publicly reachable (unauthenticated FastAPI defaults — API shape only, every real endpoint still requires auth). The process-global wake-word model (`device.py`'s documented limitation) is now practically reachable — only one device should stream mic at a time. Jarvis is only up while this PC runs both the backend and the cloudflared Windows service.

## Desktop app (Phase 6)

A real installable Windows desktop app — double-click an installer, get a Start Menu icon, double-click to launch, no terminal or Python venv involved (the original ask was explicitly "like Claude Desktop"). Built with Electron, not Tauri — both need the identical PyInstaller-sidecar pattern for the backend, so the hard part is the same either way, and Electron needed zero new toolchain on top of the project's existing Python/JS stack.

- `backend/run_packaged.py` is the PyInstaller entrypoint (`uvicorn.run(app, ...)`). Install build deps first: `pip install -r backend/requirements-build.txt`. Built via `pyinstaller --onefile --name jarvis-backend --collect-all ctranslate2 --collect-all onnxruntime --collect-all av --collect-all litellm --collect-all tiktoken_ext --collect-all faster_whisper --collect-all piper backend/run_packaged.py` — the `--collect-all` flags are needed for native/compiled deps PyInstaller's static analysis misses on its own. **Phase 21 note:** when Phase 6 packaging is next rebuilt, also add `--collect-all kokoro_onnx --collect-all espeakng_loader --collect-all phonemizer` to this command. **Milestone E note:** also add `--collect-all sounddevice` (bundles the PortAudio native lib). **Verified rebuild (2026-07-08):** the full command needed the Phase 21 flags PLUS `--collect-all language_tags --collect-all csvw --collect-all segments` — Kokoro's phonemizer chain (`phonemizer → segments → csvw → language_tags`) ships JSON data files PyInstaller's static analysis misses, and without them the frozen exe crashes at startup with `FileNotFoundError: ...language_tags\data\json\index.json`. Smoke-test the exe after building (run it once — if it reaches uvicorn startup instead of a traceback, imports are sound) before packaging with electron-builder.
- `config.py` and `voice.py` resolve `.env`/`voice_models` paths via `Path(__file__).parent`, which breaks under PyInstaller (`__file__` resolves into the temp/`_internal` bundle dir, not the real project folder). Both fall back to this machine's fixed absolute path when `sys.frozen` is set — deliberate, since this stays a single-machine personal app, not something designed for arbitrary install locations.
- `frontend/next.config.ts` has `output: "export"` — produces a static `out/` build (this app is fully client-rendered against a separate backend API, so there's no server-side Next.js feature to lose). App Router's client-side navigation fetches RSC payloads via root-relative URLs, which break under `file://`, so the export must be served over local HTTP, not loaded as a file.
- `desktop/main.js` is the Electron entrypoint: spawns the backend (dev: `python run_packaged.py`; packaged: the bundled `jarvis-backend.exe` from `extraResources`), serves `frontend/out/` via a small built-in static HTTP server, waits on `/health` before creating the window (not a guessed timeout), and loads the frontend via **`http://localhost:3000`, not `127.0.0.1:3000`** — the backend's `CORS_ORIGINS` allowlist is origin-exact, and the two are different origins to the browser even on the same machine.
- `desktop/package.json`'s `build` config drives `electron-builder` (NSIS target) to produce a real Windows installer, bundling the Stage 1 backend exe and Stage 2 static export as `extraResources`. Building the installer needs Windows Developer Mode enabled once on the machine — `electron-builder` needs symlink permission to extract an unused macOS code-signing helper package even for a plain unsigned Windows build.
- Voice models (`backend/voice_models/`) are not bundled into the installer — first run still needs the existing one-time `piper.download_voices` step, same as in dev.

## Memory & personality (Phase 7)

Single continuous session — `main.py` defaults `session_id` to a fixed `DEFAULT_SESSION_ID = "main"` instead of a random uuid (the frontend never persisted `session_id` across reloads, so every page load silently started a fresh, history-less session before this). No multi-conversation UI exists, so one ongoing relationship matches what's actually there.

Rolling summarization in `agent.py`: once 10+ messages have aged past `memory.get_history`'s most-recent-20 window, `_maybe_summarize()` folds them into a short standing summary (`summary` table in `memory.py`, tracked via a `last_summarized_id` cursor so the same messages never get re-summarized) via a plain completion call with no `tools` — sidesteps the local-model tool-calling flakiness in the Known Issue below. The summary is replayed in the system prompt alongside facts (`_build_system_prompt`), so the prompt sent to the model stays bounded no matter how long the conversation runs — only the raw DB log keeps growing.

`memory.export_memory_md()` writes `backend/memory.md` (gitignored) — an auto-regenerated, human-readable dump of current facts + the rolling summary, called every time the system prompt is built. SQLite stays the actual source of truth; this is purely a window into it, not something Jarvis reads back.

## PWA wrapper (Phase 8 — done via Milestone C)

Deferred until remote access existed (a phone can't install something pointing at `localhost`); landed with Milestone C. `frontend/public/manifest.json` (standalone display, `#02060f` background/theme matching the HUD), generated orb icons in `frontend/public/icons/` (192/512/512-maskable/apple-touch-icon — PIL-generated, replacing the stock-favicon gap for the PWA surface; the `.ico` itself is still stock), and `layout.tsx`'s `metadata.manifest`/`appleWebApp`/`icons.apple` plus a `viewport` export for `themeColor`. **Minimal service worker** (`frontend/public/sw.js`, registered by the `app/sw-register.tsx` client component in the root layout): the Milestone C plan guessed no SW was needed, but in practice browsers wouldn't offer install without one, so it exists purely to satisfy the install criteria (a pass-through `fetch` handler, **no caching** — offline Jarvis is meaningless since the backend is then unreachable). One iOS gotcha worth remembering: "Add to Home Screen" only appears in **Safari** (never Chrome/Firefox on iOS), and a service worker doesn't change that.

## Proactive reminders (Phase 9)

No backend timer loop, no WebSocket, no Electron IPC bridge — the frontend (`frontend/app/page.tsx`) polls `GET /reminders/due` every 30s and fires a standard Web Notification for whatever comes back; this works in both a normal browser tab and Electron's renderer (Chromium-based) with zero Electron-specific code. `memory.get_due_reminders()` marks rows `delivered = 1` in the same call that returns them — no separate ack round-trip. This only works while the app process is running (even minimized), not after it's fully quit — an accepted limitation rather than building an OS-level always-on service.

Reminders are created via three new agent tools — `create_reminder`, `list_reminders`, `cancel_reminder` — handled inline in `agent.py`'s `_run_tool`, the same tier as `save_fact`/`forget_fact` (not approval-gated; nothing here mutates the host). `_build_system_prompt` now includes the current date/time so the model can resolve relative phrasing ("in 30 minutes," "tomorrow at 9am") into an absolute ISO timestamp itself — and `memory.get_due_reminders()`'s due-check compares against a Python-computed `datetime.now().isoformat()`, not SQLite's `CURRENT_TIMESTAMP` (UTC, space-separated — not lexicographically comparable to the model's local, T-separated ISO strings).

## Always-listening voice (Phase 10)

> **The `/voice/listen` socket described here was replaced by `/device` (Milestone B) — see that section.** The wake-word engine, model download, `voice.py` functions, pcm-worklet, and tuning notes below all still apply; only the endpoint and the client-side orchestration moved.

Wake-word engine is `openwakeword` (Apache 2.0, fully local, no account) rather than Picovoice Porcupine — chosen specifically to preserve the no-account precedent Phase 4 set (Piper over ElevenLabs). It ships a pretrained **"hey jarvis"** model; a bare "Jarvis" wake word would need custom training from scratch and is deferred to Phase 11. Because openwakeword is Python-only, mic audio streams continuously from the browser to the backend over a WebSocket the whole time always-listening is on — the user explicitly confirmed this is fine, since the actual requirement is "only respond when addressed," not "audio never leaves the renderer."

One-time model download (same convention as Piper's `piper.download_voices` step):
```
cd backend
python -c "from openwakeword.utils import download_models; download_models(['hey_jarvis'], target_directory='voice_models')"
```

`backend/voice.py`: `_wakeword()` (same `@lru_cache` pattern as `_whisper()`/`_piper()`) loads the ONNX model via `inference_framework="onnx"` — `tflite` is the library's default but no tflite runtime is installed, so this must be explicit. `predict_wakeword()`/`reset_wakeword()` wrap it; `transcribe_pcm()` feeds raw 16-bit PCM straight to the existing whisper model as a normalized float32 array, skipping the temp-file round-trip the webm-blob push-to-talk path needs.

`backend/main.py`'s `GET /voice/listen` WebSocket runs a small per-connection state machine (`listening` → `awake` → `processing` → back to `listening`), entirely in-memory: feeds incoming 16kHz mono int16 PCM frames into the wake-word model while `listening`; once detected, buffers audio and watches for ~1.2s of RMS-energy silence (or an 8s safety cap) to know the command is finished, then runs `transcribe_pcm()` and sends the result back over the socket — or silently returns to `listening` if the transcript is empty, guarding against false wake-word triggers on background noise. Auth comes from a `?token=` query param (browsers can't set custom headers on a WebSocket handshake) verified via `auth.verify_token()`, extracted out of `get_current_user` for exactly this reuse.

`frontend/public/pcm-worklet.js` is an `AudioWorkletProcessor` that buffers the browser's mic samples into the 1280-sample (80ms) frames openwakeword expects before posting them to the main thread; `page.tsx` converts each frame to int16 and sends it over the WebSocket as a binary frame, requesting the `AudioContext` at 16kHz directly so the browser/OS handles resampling. A new "Always Listen" toggle sits next to the existing push-to-talk Mic button — this is an added mode, not a replacement. On a `transcript` message, the frontend feeds it through the same `sendUserMessage()` path the typed/push-to-talk input already uses, and — only for this wake-word-triggered path — auto-plays Jarvis's reply via the existing TTS flow, since hands-free is the entire point; typed/push-to-talk replies stay manual-play as Phase 4 established.

**Real-world tuning expected.** Backend constants (`WAKEWORD_THRESHOLD` in `voice.py`, `_SILENCE_RMS_THRESHOLD`/`_SILENCE_FRAMES_TO_STOP`/`_MAX_COMMAND_FRAMES` in `main.py`) were set from synthetic-speech testing (openwakeword's pretrained models are themselves trained mostly on synthetic TTS data, not large real-voice datasets) and have no echo cancellation — Jarvis's own spoken replies near the listening mic could plausibly confuse detection. Don't be surprised if these need adjusting after real use.

## UI redesign + tool-use transparency (Phase 12)

Two independent pieces landed together: a visual redesign of the login and chat screens, and surfacing which tools fired for each reply.

**UI redesign:** login (`frontend/app/login/page.tsx`) and chat (`frontend/app/page.tsx`) moved from plain Tailwind gray/blue to a cyan HUD theme — `Orbitron` (display) and `Share Tech Mono` (body) loaded via `next/font/google` in `layout.tsx`, exposed as `font-orbitron`/`font-hudmono` Tailwind utilities through a `@theme inline` block in `globals.css`. `globals.css` also adds a fixed scanline/vignette body background, `.glow-text`/`.glow-border` (cyan text-shadow/box-shadow), `.hud-corner` (clipped-corner panel shape), and pulse keyframes (`hud-pulse-slow`/`hud-pulse-fast`) driving the voice-state indicator dot. The push-to-talk Mic and Always-Listen buttons became icon-only (`MicIcon`/`EarIcon`/`SendIcon` inline SVGs in `page.tsx`) with a small colored status dot (`VOICE_DOT_CLASS`) replacing the old text-only voice state label. Purely visual — no behavioral change to auth, chat, or voice flows.

**Tool-use transparency:** each chat message bubble now shows a timestamp and, for Jarvis replies, small badges naming which tools were called to produce it (e.g. "⚙ web_search"). `agent.py`'s `_ChatState`/`ChatResult` gained a `tools_used: list[str]` field, appended to in `_process_tool_calls` and `resolve_approval` every time `_run_tool` actually runs a tool (not when a call is merely queued or denied) — threaded through `main.py`'s `ChatResponse.tools_used` and `frontend/lib/api.ts`'s `ChatResponse` type unchanged in shape otherwise. `page.tsx`'s `Message` type gained `time: number` (set via `Date.now()` at append time, not derived later) and an optional `tools?: string[]` populated only on the normal-reply path in `handleChatResponse` — reminders and error-fallback messages still get a `time` but never a `tools` array, since they don't go through the tool loop.

## Always-on background service (Phase 13)

`desktop/main.js` no longer quits when the window is closed — closing (the `X` button, including Alt+F4) hides the window and keeps the backend running in a system tray icon instead, so the existing reminder-polling and always-listening features actually work in the background as intended. Implemented via a `mainWindow.on("close", ...)` handler that calls `event.preventDefault()` + `hide()`; an `isQuitting` module-level flag (set only by the tray menu's "Quit Jarvis" item before `app.quit()`) is what lets a real quit bypass that interception and reach the existing `window-all-closed` teardown (kills the backend, closes the static server). A one-time native `Notification` ("Jarvis is still running in the tray") fires on the first-ever close, gated by an empty marker file in `app.getPath("userData")` — no persistence library added, matches the project's "simplest option" convention. `app.setLoginItemSettings({ openAtLogin: true })` is called unconditionally on every launch (no settings toggle — wasn't asked for). The tray/installer icon reuses the existing stock `frontend/app/favicon.ico` (the unmodified create-next-app default, never custom-designed) — a known cosmetic gap, not a blocker.

## Automated test suite (Phase 14)

`backend/tests/` — first real, permanent test suite in the repo (every prior phase was verified via throwaway scripts that got deleted). Backend-only, local `pytest` only (no CI/GitHub Actions — explicit decision). Scoped to the highest-value, most regression-prone surfaces: every `memory.py` function, `agent.py`'s tool-call/approval-gating state machine, `_maybe_summarize`'s cursor logic, and a few `main.py` endpoint smoke tests — not the 11 individual tools (network/filesystem/subprocess-heavy, out of scope) or `voice.py` (ML model loading).

`backend/tests/conftest.py` has three autouse-or-fixture pieces: `fake_acompletion` monkeypatches `litellm.acompletion` with a hand-rolled fake response shape (plain dataclasses, not `Mock`, so a wrongly-shaped fake fails loudly instead of silently auto-creating attributes); `isolated_db` (autouse) points `config.Settings.db_path` at a `tmp_path` file and monkeypatches `get_settings` in `config`, `memory`, *and* `agent` separately (each does `from config import get_settings`, a name-rebind into its own namespace — patching `config.get_settings` alone does nothing for the other two); `clear_pending` (autouse) resets `agent._PENDING` between tests since it's module-level mutable state. `pytest.ini` sets `asyncio_mode = auto` so no test needs `@pytest.mark.asyncio`.

**Known caveat, not a bug:** `test_main.py`'s auth tests work because `auth.py`'s `get_current_user` dependency (`Depends(get_settings)`) captured the real, unpatched `config.get_settings` function object at module-import time — `isolated_db` patching the `get_settings` name doesn't change that. Token creation and verification still agree because both ultimately read the same real `.env`'s `JWT_SECRET`, not because of explicit synchronization — incidental, not designed, flagged with a comment in the test file.

Run with `cd backend && pytest` — no CI runs this automatically, so it's a manual pre-commit habit.

## Vision/multimodal input (Phase 16)

Two pieces: `POST /chat/image` (multipart upload, attach an image in chat and ask about it) and a `screenshot` agent tool (approval-gated, same tier as `run_code`/`write_file`) so Jarvis can capture and look at the desktop itself. Both route to `ollama_vision_model` ("llava") instead of the main text model — `_resolve_model(settings, has_image=...)` in `agent.py` picks the model per-call. `tools/computer.py`'s `screenshot()` uses `mss` to grab the primary monitor and returns base64 PNG; `agent._append_tool_result` special-cases it to inject an `image_url` content block instead of literal tool-result text.

**Image-attached turns omit tools entirely** — both the API-level `tools`/`tool_choice` kwargs *and* the system prompt's tool-usage instructions. The instructions text was split out of `_BASE_SYSTEM_PROMPT` into a separate `_TOOL_INSTRUCTIONS` constant, only appended when `include_tools=True`. This took two attempts to get right: dropping just the API `tools` param wasn't enough — llava kept echoing tool-call-shaped JSON as plain text instead of describing the image, because the system prompt's prose ("Use screenshot to...", "call save_fact...") was still priming it even with no `tools` schema sent. Same reasoning Phase 7's `_maybe_summarize` already applies to its own no-tools completion call.

A second, unrelated confound surfaced during live testing: earlier broken test runs had caused the model to hallucinate `save_fact` calls with junk content (`greeting: hello`, `user_id: 123456`, etc.), and since facts are injected into every system prompt regardless of session, that kept confusing the model even after the prompt fix landed. Fixed by clearing the polluted facts — a data cleanup, not a code change; don't be surprised if facts look sparse going forward.

**Verified live** against the real running backend with llava on CPU (~2-4 min per round-trip): with a clean session and clean facts, the model correctly describes the attached image's actual content instead of hallucinating a tool call. Description *accuracy* itself is mediocre (llava on CPU misread some details in testing) — that's model quality, not a plumbing bug.

**Known related risk, not fixed:** the screenshot path drops `tools` from the API call for the round that actually sees the captured image, but the system message already in the conversation history from round 1 (built when tools were legitimately available, since the model needs them to decide to call `screenshot` in the first place) still carries the full tool-instructions text. The same hallucination class could theoretically resurface there — flagged, not reproduced or fixed.

## Browser-level tool (Phase 17)

`tools/browser.py`'s `read_page(url)` fetches a URL and returns its readable text (script/style stripped, whitespace-collapsed, truncated at 8000 chars — same convention as `computer.py`'s `read_file`). Registered in `tools/__init__.py` and `agent.py`'s `_TOOLS`/`_TOOL_INSTRUCTIONS`, ungated (not in `_APPROVAL_REQUIRED`) — confirmed with the user, since it's read-only and no more capable than `web_search`, just deeper into one page.

Because it's ungated and the URL is model-chosen, `_is_safe_url` rejects non-http(s) schemes and resolves the hostname to refuse loopback/private/link-local targets (e.g. `localhost`, `127.0.0.1`) before fetching — a boundary check on a new network-facing input source, not speculative hardening.

**Verified directly** (bypassing the LLM, per the project's standard convention): a real fetch against `https://example.com` returned actual page text; `http://localhost:8000/health` was correctly refused. **Live end-to-end through chat reproduced the existing Known Issue** (`llama3.1:8b`'s unreliable tool-call judgment, documented in `HANDOFF.md`) rather than a new bug — asked twice, including once naming `read_page` explicitly, and the model called `web_search` three times both times instead, exhausting the round budget. The tool itself works; getting the *current* text model to reliably choose it is the same pre-existing, already-accepted limitation every other tool added since Phase 3 has run into.

## Screen monitoring (Phase 22)

Two new tools in `agent.py` — `watch_screen` (approval-gated) and `clear_screen_watch` (inline, ungated) — plus a background asyncio loop started from `main.py`'s `lifespan()`.

**`_SCREEN_WATCH`**: module-level `dict | None` in `agent.py` storing `{condition, interval_seconds, last_checked}`. One watch at a time, in-memory only (lost on backend restart — same accepted limitation as `_PENDING`). `_set_screen_watch()` wraps the single `global` assignment so the SyntaxError from multiple `global` declarations in different branches is avoided.

**`_screen_monitor_loop()`**: asyncio coroutine that sleeps 10s between ticks, checks whether enough time has elapsed since `last_checked`, then captures a screenshot via `tools.computer.screenshot` and calls `_check_screen_condition()` (a direct `litellm.acompletion()` call with the vision model, same `_resolve_model(settings, has_image=True)` path Phase 16 uses). On a YES answer it clears the watch and fires `memory.create_reminder()` with `fire_at=datetime.now().isoformat()` — the existing `/reminders/due` polling loop delivers the alert with zero new endpoints or frontend changes.

**Minimum 300s interval** — hard floor enforced in both `_describe_action()` (so the approval prompt shows the real value) and `_run_tool()`. Vision on CPU takes 2–4 min; a shorter interval would queue up checks faster than they complete.

**One-shot semantics**: the watch fires once, then clears itself. The user sets another watch explicitly if they want continued monitoring — no repeated-alert complexity.

**`watch_screen` is approval-gated** (added to `_APPROVAL_REQUIRED`): it starts persistent background desktop surveillance, same reasoning as `screenshot`. `clear_screen_watch` is not gated — safe, non-destructive, handled inline like `cancel_reminder`.

**Live vision test blocked by missing model**: `_check_screen_condition()` was verified to reach the Ollama API correctly (screenshot captured, Pillow image conversion succeeded); the call fails because no vision model (`llava`) is pulled — the same pre-existing gap as Phase 16's `screenshot` tool. `ollama pull llava` is required before screen monitoring will fire alerts in practice. Tests cover the state machine fully without a real model (fake_acompletion).

## Local file search / document Q&A (Phase 23)

Two new tools in `tools/document.py`, registered in `tools/__init__.py`, dispatched via the TOOLS registry — same pattern as `read_file`/`web_search`/`read_page`. Both ungated (read-only).

**`search_files(query, directory=None)`**: `pathlib.rglob` + `re.search` content search across text files (`.txt .md .py .js .ts .json .yaml .yml .csv .log .xml .html .rst .toml .ini .cfg` and common code extensions). Skips files > 1 MB and excludes `.venv`, `.git`, `node_modules`, `__pycache__`, `dist`, `build` directories. Returns up to 10 matching files, up to 3 snippets per file (file path + line number + 120-char snippet). `directory` defaults to `get_settings().file_search_root` — a new `file_search_root: str = str(Path.home())` setting in `config.py`, overridable via `FILE_SEARCH_ROOT` in `.env`. Skipping PDFs is intentional — those go through `read_document`.

**`read_document(path)`**: reads any file, extracting text via `pypdf` when the extension is `.pdf` (pages joined with `\n\n`), plain text read otherwise. Truncates at 8000 chars (same `_MAX_READ_CHARS` convention as `read_file`). `pypdf` is pure Python — no native extensions, works on Windows/Python 3.12.

**No new test file**: per Phase 14's convention, `tools/` filesystem implementations are out of automated pytest scope. Direct verification was done via throwaway script; 39/39 existing tests pass.

## JARVIS holographic avatar (Phase 25)

`frontend/app/components/JarvisOrb.tsx` — new canvas component. `frontend/app/page.tsx` — two-column layout, `handleSpeak` upgraded with Web Audio API, `orbAnalyser` state, derived `orbState`. `frontend/app/globals.css` — two new keyframe/class pairs for orb-container glow.

**Layout**: the page is now two columns. Left (220px, hidden below sm): `JarvisOrb` canvas + HUD readout rows (`SYSTEM · ONLINE`, `NEURAL LINK · ACTIVE`, etc., plus a dynamic `STATUS` row). Right: the existing messages panel. Voice console / image preview / input form remain at the bottom, spanning full width.

**Canvas drawing** (180px, 60fps rAF loop):
- 5 concentric rings at radii 42/60/80/102/122px, each rotating at its own speed/direction with dashed or solid strokes
- 20 ambient particles orbiting between the rings, distributed via golden-angle spread, angles stored in a `useRef` to persist across re-renders
- `ringAngles` also a `useRef` so ring positions don't jump on state transitions
- Core radial gradient that pulses based on state; crosshair and compass tick marks on ring D

**State-aware animation** (`orbState` derived from existing state, never a separate `setState`):
- `idle` — slow rotation, gentle 6% core breathe
- `thinking` (when `loading`) — 3× ring speed, ring C becomes 3 chasing arcs
- `speaking` (when `orbAnalyser !== null`) — 128 radial frequency bars burst from ring B, length/brightness driven by `AnalyserNode.getByteFrequencyData`
- `listening` (push-to-talk recording or wake-word `awake`) — circular oscilloscope on ring A, amber color, driven by `getByteTimeDomainData`

**Web Audio pipeline** (in `handleSpeak`): `HTMLAudioElement → createMediaElementSource → AnalyserNode (fftSize=256) → ctx.destination`. New `AudioContext` per playback, closed in `audio.onended` — never accumulates more than one live context.

No new npm packages. No backend changes.

## Browser automation (Phase 24)

`tools/browser_automation.py` — 6 tools over a persistent Playwright session, approval-gated (all except `browser_close`).

**Module-level state, not `@lru_cache`**: the browser session needs to be teardownable via `browser_close`. Three module-level globals (`_playwright_instance`, `_browser_instance`, `_page_instance`, all `None` initially) with `_ensure_page()` lazy-initializing on first use — same pattern as `_SCREEN_WATCH` in `agent.py`.

**Sync Playwright + `asyncio.to_thread`**: Playwright's sync API fits the existing tool pattern (all tools use sync implementations wrapped in `asyncio.to_thread`). No async-API context-manager complexity needed.

**`headless=False`**: visible browser — appropriate for a personal desktop tool. The user can see what Jarvis is doing.

**Tools:**
- `browser_navigate(url)` — `page.goto(url, wait_until="domcontentloaded", timeout=15000)`
- `browser_click(selector)` — CSS selector click
- `browser_fill(selector, value)` — fills a text input
- `browser_submit()` — presses Enter (submits the currently focused input)
- `browser_get_text()` — `page.inner_text("body")`, truncated at 8000 chars
- `browser_close()` — closes browser, stops playwright, resets all 3 globals to None

**Approval gating**: `browser_navigate`, `browser_click`, `browser_fill`, `browser_submit`, `browser_get_text` are all in `_APPROVAL_REQUIRED`. `browser_close` is not — safe cleanup, same reasoning as `clear_screen_watch`.

**`browser_fill` approval description shows the selector, not the value** — avoids surfacing potentially sensitive text (passwords, etc.) in the approval prompt.

**One-time setup** after `pip install -r requirements.txt`:
```
cd backend
.venv\Scripts\playwright install chromium
```
Downloads Chromium browser binaries (~150 MB). Not automated; same convention as `piper.download_voices` / `ollama pull`.

**Test**: `test_browser_navigate_requires_approval` added to `test_agent_approval.py` (1 new test, 40/40 total). Per Phase 14's convention, no test file for `tools/browser_automation.py` itself (network/subprocess-heavy). Verified directly: `browser_navigate("https://example.com")` opened a visible Chromium window, `browser_get_text()` returned the page text, `browser_close()` closed it cleanly.

## Settings tab + onboarding wizard (Phase 41)

All integration setup (LLM keys, Gmail, GitHub, Spotify, voice models, Ollama models, Playwright) is doable from the app: a `/settings` page (config editor + live status pills + one-click installers with progress) and a `/setup` first-run wizard (login auto-redirects there while default credentials are active).

**Conventions this added — follow them when touching config:**

- **All `.env` writes go through `backend/envfile.py`'s `write_env_values()`** — line-surgery replace/append preserving comments and order, atomic `os.replace`, rejects newlines in values. It also updates `os.environ` for the written keys: litellm's import `load_dotenv()`s the `.env` into the process env, and pydantic-settings gives env vars precedence over the file, so without the sync a fresh `Settings()` would keep the stale startup values. Callers serialize (bool → `"true"/"false"`, list → `json.dumps`).
- **`backend/setup_api.py`'s `_FIELDS` registry is the single source of truth** for which Settings fields are editable via the API, which are secrets (GET returns a `••••`+last-4 mask; the frontend only sends a secret when the user typed a new value), and which are `restart_required` (consumers that only run at startup: calendar, briefings, cors_origins). New Settings fields that should be user-editable get a `_FIELDS` entry + a form field in `frontend/app/settings/page.tsx`.
- **`jarvis_password`/`jwt_secret` are not in `_FIELDS`** — they only change together via `POST /setup/secure` (min 8 chars, fresh `token_hex(32)` secret). Old tokens die; the frontend re-logins silently using the username kept in localStorage since login.
- **After any config write**: `get_settings.cache_clear()` (auth's captured `Depends(get_settings)` is the same lru_cache object, so fresh values propagate), and re-run `agent.setup_llm()` if LLM fields changed.
- **Installer jobs** (`_JOBS`/`_TASKS` in `setup_api.py`, in-memory like `agent._PENDING`): `POST /setup/install/{name}`, 409 while running, snapshot polling via `GET /setup/install/status`. New installers = a runner coroutine + a `_RUNNERS` entry + a row in the frontend `INSTALLERS` lists.
- **Spotify OAuth runs in-app** (`POST /setup/spotify/connect`) — same flow as `tools/spotify_auth.py` (kept as fallback), browser opens on the backend machine (run it at the PC), refresh token written to `.env`, `tools.spotify._token_cache` cleared.
- **Frontend gotcha (fixed, don't reintroduce)**: don't gate initial page-load fetches on one `Promise.all` — a slow `/setup/status` probe can land a stale install-jobs snapshot after an Install click and clobber its running state. Set state per-fetch; set the running job optimistically after POST.

Tests: `tests/test_envfile.py`, `tests/test_setup_api.py` (72 total). The fixture patches `setup_api.get_settings` with an `lru_cache`d fake so `cache_clear()` works, and strips Settings keys from `os.environ` so the tmp `.env` actually governs.

## Unified /events channel (VISION.md Milestone A)

> **The `/events` endpoint described here was replaced by `/device` (Milestone B) — see that section.** Everything else — `events.py`, `_events_loop()`/`_push_due_events()`, insert-time `notify()` sites, the delivered-on-push semantics — is unchanged and still authoritative.

One authenticated `GET /events` WebSocket replaces the three 30s frontend polling loops (`/reminders/due`, `/briefings/due`, `/task-results/due` — endpoints removed). Typed events: `{type: "reminder" | "briefing" | "task_result", ...row fields}`.

- **`backend/events.py`** — in-process pub/sub, imports nothing from the app (so `agent.py` can import it cycle-free). Subscribers are the WebSocket objects themselves; `publish()` sends directly and drops dead sockets — deliberate deviation from VISION.md's queue-per-connection sketch, because a dead socket's queue would silently swallow events already marked delivered. `notify()`/`wait_for_work(timeout)` is an `asyncio.Event` wake signal.
- **`main.py`'s `_events_loop()`** (always-on lifespan task) drains `_push_due_events()` — all three `get_due_*` tables plus the conditional-reminder evaluate/requeue logic (moved out of the old endpoint) — but **only when a client is connected**: `get_due_*` marks rows delivered, and undelivered rows are the offline buffer, flushed when a client connects (the `/events` endpoint `notify()`s after subscribing). It wakes on `notify()` or a 30s tick (the tick covers time-scheduled reminders coming due; same latency as the old poll).
- **Insert-time `events.notify()`** makes briefings, task results, and screen/system monitor alerts near-instant: after `create_briefing` (briefing loop), `create_task_result` (`_run_autonomous_task`), and the two monitor-alert `create_reminder` sites in `agent.py`. When adding a new deliverable type: add a `get_due_*` + drain entry, `notify()` after insert, and a `type` case in `page.tsx`'s `handleEvent`.
- **Auth**: `?token=` query param via `auth.verify_token`, same as `/voice/listen`. The endpoint blocks on `receive_text()` purely to detect disconnect (clients never send).
- **Frontend**: `page.tsx` opens the socket in the old polling `useEffect`'s place, dispatches by `type` to the same Notification + chat-bubble logic, reconnects 5s after any drop. `JarvisEvent` union type in `api.ts`; the three `getDue*` fetch wrappers are gone.
- Known accepted window: an event published the instant its only subscriber vanishes is lost (marked delivered, sent to nobody) — same class as Phase 9's accepted "crash between fetch and notification" gap.

## Device protocol + server-side voice loop (VISION.md Milestone B)

One authenticated `GET /device` WebSocket replaces both `/events` (Milestone A) and `/voice/listen` (Phase 10). The backend now owns the whole hands-free loop — audio in → wake word → STT → chat → speak out — so any hardware that can stream mic audio and play/render what it's told is a full Jarvis. `backend/device.py` owns the protocol; `main.py`'s endpoint is a thin auth wrapper (`?token=` via `verify_token`, close 1008) that calls `device.handle(websocket, DEFAULT_SESSION_ID)`. `device.py` imports `agent`/`events`/`voice`/`config`, never `main` (main imports it).

**Wire protocol.** All JSON messages are single text frames; the only binary frames are inbound mic PCM (16kHz mono int16, 1280-sample/80ms chunks — unchanged from `/voice/listen`). Inbound: `hello` (required first message, declares `capabilities` ⊆ {`mic`,`speaker`,`display`,`camera`}; malformed/non-hello first → error + close 1002), binary mic frames (requires `mic`, else error + close 1002), `text` (typed input for dumb devices; the browser doesn't use it), `approval_response` (display devices). Unknown types — including the **reserved names `image_frame` and `button`** (Milestone D placeholders, deliberately no stub code) — get `{"type":"error"}` with the connection left open. Outbound, gated by declared capabilities: `state` (`listening`/`awake`/`processing`, mic devices), `display` (`role` user/jarvis + `text`; `tools_used`/`images` on jarvis role — the user-role echo is how the browser renders the transcript bubble), `speak` (base64 WAV), `approval`, the pass-through event types (`reminder`/`briefing`/`task_result`), and `error`.

**Capability gating decisions:**
- **Only display devices subscribe to `events.py`** — `get_due_*` marks rows delivered on push, so delivering to a speaker-only device that can't render them would silently lose them.
- **`speak` is base64-in-JSON, not header + trailing binary frame** — a two-frame sequence is a cross-message invariant every concurrent sender must not break; one `send_json` under the lock is atomic for free. +33% size on a few-hundred-KB WAV is irrelevant on localhost. Inbound mic stays raw binary because it's a continuous high-rate stream — deliberate asymmetry.
- **Send serialization is a per-connection `asyncio.Lock`** in `DeviceConnection.send_json()`, not an outbound queue+sender task: three tasks send concurrently (reader, chat task, `_events_loop` via `events.publish`), and a queue would break `publish()`'s dead-socket detection (a queue put never raises, so events already marked delivered would vanish silently — the exact failure Milestone A's design avoids). `events.subscribe()` receives the `DeviceConnection` itself, duck-typed on `send_json`.

**Chat flow.** `_handle_audio` **drops mic frames while `busy`** — the critical concurrency rule: a chat round takes minutes on local CPU, and the reader must keep draining so the receive buffer never bloats and stale audio is never queued. The wake/silence machine is otherwise lifted verbatim from `/voice/listen`. On end-of-command: `transcribe_pcm` → empty transcript = false trigger, back to idle; else `agent.chat()` (plain, no token streaming to devices) → `_deliver`: display user echo first, then jarvis `display` before the seconds-long `voice.synthesize`, then `speak`, then idle (`state: listening`). A `try/except` around the whole command task means an LLM failure sends a best-effort error and never wedges `busy`.

**Approvals from socket-origin chats** are pushed as `{"type":"approval"}`: display devices answer with `approval_response` (the connection stays `busy`, frames dropping, until answered or disconnect; the continuation can pause again on the next gated tool). Devices without display get the description folded into the spoken reply and the approval auto-denied — the `_briefing_loop` deny pattern.

**Browser as device #1** (`page.tsx`): one always-open `/device` socket (5s reconnect) sends `hello ["mic","speaker","display"]` up front — the Always-Listen toggle only starts/stops streaming mic frames into that same socket (reading `deviceWsRef` per-frame so reconnects are picked up); it never re-handshakes. Server-pushed `display` messages replace the old client-side orchestration (`handleWakeTranscript` is gone); `speak` feeds `playWavBlob` (extracted from `handleSpeak`), so the orb visualization works for server-pushed audio too. `state` messages only update the HUD while the mic toggle is on. `PendingApproval` gained `via: "http" | "device"` — device-origin approvals answer over the socket (no loading state; the continuation arrives async), http-origin ones still `POST /chat/approve`. **What stays HTTP:** typed chat (`POST /chat/stream` SSE), push-to-talk (`POST /voice/transcribe` fills the input box), manual play links (`POST /voice/speak`), image chat, and typed-chat approvals.

**Accepted limitations** (commented in `device.py`): `voice.predict_wakeword`/`reset_wakeword` wrap one process-global openwakeword model — two simultaneously-streaming mic devices would corrupt each other's detection (single user, one physical mic in practice). `POST /chat/approve` could theoretically resolve a device-origin approval, leaving that connection `busy` until disconnect — no real caller does this. Closing pre-accept on bad auth surfaces to real WebSocket clients as an HTTP 403 handshake rejection (TestClient maps it to close 1008) — same as the old endpoints.

**Tests:** `tests/test_device.py` (handshake rejection, event-backlog delivery ported from `test_events.py`, capability gating, text chat, approval round-trip + speaker-only auto-deny, the wake→transcribe→reply→speak sequence with monkeypatched `voice` fns, reserved-type error, binary-without-mic close). `test_events.py` keeps only the endpoint-free `publish()` unit test.

## Native always-on voice (VISION.md Milestone E)

`backend/local_voice.py` makes **this PC itself an ambient Jarvis** — the backend opens the local mic and speaker directly (via `sounddevice`/PortAudio) and runs the whole hands-free loop (wake word → STT → chat → TTS) with **no browser, tab, or WebSocket**. The browser/PWA can never be an always-on ear (iOS freezes backgrounded web apps and reserves wake-word hardware for Siri); the machine already running the brain is the one that can be the ear. Milestone B already moved the loop server-side — this just swaps the transport from a socket to local audio I/O.

Off by default behind **`LOCAL_VOICE_ENABLED`**; `run(session_id)` is started/cancelled from `main.py`'s `lifespan` exactly like `_briefing_loop` (added to the teardown cancel list). Optional `AUDIO_INPUT_DEVICE`/`AUDIO_OUTPUT_DEVICE` (sounddevice index or name; blank = default) for machines with several mics/speakers. All three are `_FIELDS` entries (`restart_required`, the loop only starts at startup) with form fields in the Settings "Native voice" section.

**Reuse-vs-duplicate — mirrored, not extracted** (VISION.md option a): `local_voice.py` re-implements `device.py`'s ~40-line wake/silence machine (welded to `DeviceConnection.send_json`) against a PortAudio stream, reusing only the `voice.*`/`agent.*` primitives and the four wake-word tuning constants in `Settings`. Tested `device.py` is untouched.

**Thread bridge:** `sd.InputStream` (16kHz mono int16, 1280-sample/80ms blocks — the exact frame shape `pcm-worklet.js` produced) with a callback on PortAudio's thread that drops frames into a `queue.Queue`; the async consumer pulls via `await asyncio.to_thread(pcm_q.get)`. Playback is `sd.play()` + `await asyncio.to_thread(sd.wait)`.

**Half-duplex is the load-bearing detail** (Phase 10 flagged the echo risk but never had a co-located speaker; here it's mandatory). A `threading.Event` `capturing` gate: the callback only enqueues while set. The instant a command ends the gate is **cleared** and stays closed through transcribe → chat → synthesize → playback (also bounding queue memory), then for a `_PLAYBACK_TAIL_SECONDS` (default `0.6`) decay tail; then the queue is drained, `voice.reset_wakeword()` wipes the model's streaming state, and the gate reopens — so Jarvis's own TTS, and the "hey jarvis" inside its own speech, can't retrigger. **The tail is the thing most likely to need real-world tuning** — raise it if the reply retriggers.

**Accepted decisions:** approval-gated tools are denied and folded into the spoken reply (no display to ask on — the same speaker-only pattern as `device.py._deliver`). `sounddevice` is **lazy-imported inside `run()`** so a missing/broken PortAudio native lib can't break backend startup or `import local_voice`; any open failure prints a WARNING and exits the task quietly (backend keeps running — the briefing/radicale precedent). **Mutual exclusion is documented, not enforced:** one process-global openwakeword model means the local ear and a browser always-listen session would corrupt each other's detection — don't run both (local ear is the default; the browser toggle is for when you're at the screen). No test file — audio-hardware/thread-heavy code is out of pytest scope, same as `voice.py` (114-test suite stays green after the new import + config fields).

## Model / latency strategy (VISION.md Milestone G)

**Decision (2026-07-08, with the user):** stay **fully local** — no cloud/API routing. The desktop will get an **RTX 3060** (exact VRAM TBD), so the *latency* half of the constraint (one tool round ≈ 221s on the dev laptop's CPU) is a hardware fix, not a code one: an 8B/14B on a 3060 runs in seconds, and the code is identical (only `OLLAMA_MODEL` changes — a one-line swap when the card lands). This milestone therefore builds only the **portable, hardware-independent half: tool-selection reliability**, which a bigger GPU does *not* fix on its own.

**The problem it fixes:** every chat turn offered the model **all ~65 tool schemas** (`_TOOLS`), with heavily-overlapping descriptions — the root of the recurring "called `web_search` 3× instead of `read_page`" failure every tool-adding phase hit. A small local model can't reliably pick one of 65.

**Context-gated tool exposure** (`agent.py`, no new deps, no extra model round): a `_CORE_TOOLS` set (always offered: `web_search`, `read_page`, `save_fact`/`forget_fact`, the three reminder tools, and `run_task` — compound goals have no reliable keyword, so it stays core per the user) plus `_TOOL_GROUPS` (18 groups: email, calendar, tasks, notes, contacts, files, browser, documents, weather, spotify, github, finance, discord, system, screen, clipboard, image). `_select_tools(text)` returns core + any group whose keywords hit `text`; single-word keywords match **whole tokens** (via `re.findall(r"[a-z0-9']+", ...)` — so "art" never fires on "start", "pr" never on "prepare"), multi-word keywords match as a substring. Wired into `chat()` and `stream_chat()` where `kwargs["tools"] = _TOOLS` used to be — `_TOOLS` stays the source of truth the groups index into. Measured effect: a generic turn drops **65 → 8** tools offered, email → 12, files+docs → 16.

**`_gate_text(message, history)`** scans the current message **plus the last two user messages** from history (already loaded), so a follow-up ("reply to it" after an email turn) keeps the prior group's tools warm without any new state.

**Also:** sharpened the confusable descriptions in the web-vs-local cluster (`web_search` / `read_page` / `search_files`) so the model can tell "the internet" from "one URL" from "the user's local files".

**Accepted limitation:** keyword gating can miss a badly-phrased domain request; the always-on core (`web_search`/`read_page`) is the safety net and keyword lists are deliberately generous. This is a heuristic, matching the no-vector-store precedent. **Deliberately not done** (per the user's scope choice): no tool *merging* (the 7 `list_*` etc. stay separate), no cloud/API per-turn routing, no default `OLLAMA_MODEL` change. `run_task`'s autonomous sub-agent (`_run_autonomous_task`) still gets its own ungated subset — gating is the interactive chat path only.

**Tests:** `tests/test_tool_selection.py` (9 tests, pure-function — no model/DB) covers registry integrity (every tool in exactly one bucket, no orphans/typos), core-only for generic queries, per-group gating, whole-word false-positive guards, multi-word matching, and the warm-window follow-up. Full suite green.

**Target-model guidance for the 3060** (set `OLLAMA_MODEL` when the card is in hand): 12GB → `qwen2.5:14b-instruct` (Q4, ~9GB, strongest local tool-caller that fits) or `qwen2.5:7b-instruct` with headroom; 8GB → `qwen2.5:7b-instruct` / `llama3.1:8b` fully on GPU. A 14B spilling to CPU on an 8GB card would erase the speed win.

## Smart-home control (VISION.md Milestone H)

Home Assistant (HA) integration — the iconic "turn off the lights" capability. `backend/tools/homeassistant.py` mirrors the `tools/github.py` REST template exactly (`httpx.AsyncClient`, Bearer token, `_NOT_CONFIGURED` string, `httpx.HTTPError` → friendly message; no new deps). Idle until configured — same convention as Spotify/Discord/GitHub.

**Config:** `homeassistant_url` + `homeassistant_token` (a long-lived access token from the HA profile page) in `config.py`, editable in Settings (`_FIELDS` entries in `setup_api.py`, a "Home Assistant" section in `frontend/app/settings/page.tsx`, and a `homeassistant.configured` status pill). `_config()` reads both, strips a trailing slash off the URL, returns `None` (→ `_NOT_CONFIGURED`) if either is blank.

**Five semantic tools** (chosen over one generic `ha_call_service` so a small local model picks them reliably — consistent with Milestone G): `list_devices(domain?)` (`GET /api/states`, filtered to controllable domains `light/switch/fan/climate/cover/lock/media_player/input_boolean`, capped at 60 so a big house doesn't blow context — this is how the model learns entity_ids), `get_device_state(entity_id)`, `control_device(entity_id, on|off|toggle)`, `set_temperature(entity_id, temperature)`, `set_brightness(entity_id, brightness_pct)`. `control_device` posts to HA's **generic `homeassistant.turn_on/turn_off/toggle` services**, which dispatch to the entity's real domain — so one tool covers lights/switches/fans/etc.

**Ungated** (not in `_APPROVAL_REQUIRED`, no `_describe_action` entries) — deliberate, per the user: on speaker-only voice/satellite devices approval-gated tools are auto-denied (`device.py._deliver`, `local_voice.py`), so gating `control_device` would break the hands-free "hey jarvis, turn off the lights" use case that is the whole point. Low stakes for lights/switches. Reads are ungated too. Revisit only if high-stakes devices (smart locks/garage) are added later.

**Wiring** is the standard tool-add checklist: registered in `tools/__init__.py` (dispatch is automatic via `_run_tool`'s catch-all `TOOLS[name](**args)` — no inline branch), schemas in `agent.py`'s `_TOOLS`, usage text in `_TOOL_INSTRUCTIONS`, and a **`smart_home` group in `_TOOL_GROUPS`** (required — Milestone G's `test_registry_integrity` fails on any unbucketed tool). Tests: `test_tool_selection.py` extended (registry integrity + a "turn off the living room lights" gating assertion); no test file for `homeassistant.py` itself (network I/O, out of pytest scope per Phase 14, same as Spotify/Discord/GitHub).

**Live end-to-end is deferred until an HA instance exists** — the user will stand one up. Until then the tools return `_NOT_CONFIGURED`; the true acceptance test ("turn off the office light" actually toggling a physical device) runs once the URL+token point at a real HA.

---

## Voice satellites (VISION.md Milestone F)

Dumb ears/mouths in every room, one brain. A satellite is a thin standalone client (`satellite/satellite.py`) that speaks the Milestone B `/device` protocol: it streams 16kHz mono int16 mic frames (1280-sample/80ms — the same contract as `pcm-worklet.js` and `local_voice.py`) in and plays the base64-WAV `speak` messages out. The server already owns the whole loop (wake word → STT → chat → TTS), so the satellite carries **no ML** — it runs on a Raspberry Pi (or this laptop for testing). It's essentially `local_voice.py`'s audio I/O pointed at the socket instead of at in-process calls.

**The `satellite/` dir is standalone** — imports nothing from `backend/`, reuses only the wire contract. `satellite.py` (async client: `sounddevice` capture → `websockets` send; receive → `sd.play`), `requirements.txt` (`sounddevice`, `numpy`, `websockets` — no `requests`, the token is static), `config.sample` (→ copy to `config`, which is **gitignored** since it holds a token), `README.md` (Pi setup, PortAudio apt note). Declares capabilities **`["mic","speaker"]` only — no `display`**: approval-gated tools auto-deny and fold into the spoken reply (`device.py._deliver`), ungated tools (incl. Home Assistant) work hands-free, and a speaker-only device is correctly *not* subscribed to `events.py` (it can't render reminders and `get_due_*` marks them delivered on push).

**Long-lived device tokens** (revocable, DB-backed) — provisioned on the PC, pasted into each satellite's `config`. The satellite authenticates exactly like the browser (`?token=` on the `/device` socket), it just uses a device token instead of a password-derived one:
- `memory.device_tokens` table (`id` = jti, `name`, `created_at`); row presence = valid, delete = revoke. CRUD: `create_device_token`/`list_device_tokens`/`delete_device_token`/`device_token_exists`.
- `auth.create_device_token(settings)` mints a JWT with `{sub, jti, scope:"device", exp: +10y}` signed with the existing `jwt_secret`; `auth.decode_token()` (new, returns payload; `verify_token` now delegates to it). **Rotating the password rotates `jwt_secret` → all device tokens die; re-mint.**
- `main.py`'s `/device` endpoint: `decode_token` → if `scope=="device"`, `await memory.device_token_exists(jti)` must be true (else close 1008 — the revocation check). User tokens skip the DB check.
- Provisioning three ways (per the user): authenticated `/devices` router (`devices_api.py`: POST mint / GET list / DELETE revoke — token returned once on POST), `backend/manage_devices.py` CLI (`add "name"` / `list` / `revoke <id>`, talks to the DB directly), and a **Settings → Satellites** panel (`api.ts` `listDevices`/`createDevice`/`revokeDevice`, custom section in `settings/page.tsx` — not a `_FIELDS` config section).

**`playback_done` protocol (half-duplex echo gate)** — the one change to tested `device.py`, coordinated across the browser too. The problem: the server used to clear `busy` and go back to `listening` the instant it *sent* `speak`, but the audio actually plays on the device *after* that — so the device's own TTS (and the "hey jarvis" inside it) could retrigger the wake word. Fix: after sending `speak` to a speaker device, `_deliver` sets `conn.awaiting_playback` and **stays busy** (mic frames keep dropping) instead of idling; the device sends `{"type":"playback_done"}` when playback finishes, which triggers `voice.reset_wakeword()` + `_set_idle`. A `playback_epoch` counter tags each playback so a stale timeout guard (`_PLAYBACK_TIMEOUT_SECONDS=60`, the safety net for a client that never reports) can't force-idle a newer one; a *crashed* client disconnects and is cleaned up by the reader loop instead. **The browser is device #1** — `page.tsx`'s `playWavBlob` gained an `onEnded` callback (fired on `audio.onended` *and* in the `catch`, so a playback failure still releases the gate); the device-socket `speak` branch passes it to send `playback_done`. The satellite client also gates its own capture off during playback + a `PLAYBACK_TAIL_SECONDS` (0.6) decay tail — belt (server holds busy) and suspenders (client doesn't ship self-audio).

**One mic source at a time** — the server's wake-word model is process-global (documented in `device.py`/`local_voice.py`), so don't run a satellite at the same time as the PC's native local ear (`LOCAL_VOICE_ENABLED`) or a browser always-listen session against the same backend. Documented, not enforced (single user).

**Tests:** `test_device.py` updated (`test_device_wakeword_flow` now sends `playback_done` before expecting `state: listening`; speaker tests send it to release the gate cleanly) + `test_device_playback_done_without_pending_errors`; new `tests/test_devices_api.py` (mint/list/revoke round-trip, auth required, and connect-then-rejected-after-revoke on the `/device` socket). No test file for the standalone `satellite/` client (audio-hardware/thread-heavy, out of pytest scope per Phase 14, same as `voice.py`/`local_voice.py`). Live end-to-end is proven on the laptop against the running backend (with `LOCAL_VOICE_ENABLED=false` to avoid the one-mic conflict); a real Pi is a drop-in deploy of the same client.

---

## Memory durability / backup (VISION.md Milestone I)

The entire relationship with Jarvis lives in **one SQLite file** (`backend/jarvis.db` — facts, rolling summary, conversation history, reminders, tasks, notes, contacts, transactions, task results, device tokens). This adds scheduled, consistent snapshots so one corruption or bad disk doesn't lose everything. No new broker/ORM (per VISION's "What NOT to do") — a lifespan task + stdlib, mirroring `_briefing_loop`/`local_voice`.

**Mechanism — `VACUUM INTO`** (`memory.backup_db()`): one SQL statement over an `aiosqlite` connection produces a consistent, compacted copy — no torn-file risk (the DB uses the default rollback journal, so a plain `shutil.copy` could capture a half-written file). Verified `VACUUM INTO ?` parameter binding works on the bundled SQLite (3.49.1). `resolve_backup_dir(settings)` is the single source of truth for the snapshot location, shared by the loop and the CLI so they never drift.

**Cadence/retention — `main._backup_loop()`**: snapshot on startup **and** every 24h (`_BACKUP_INTERVAL_SECONDS`), keeping the newest `_BACKUP_KEEP = 7` (timestamped `jarvis-YYYYMMDD-HHMMSS.db`, pruned by sorted-name — second-resolution timestamps never collide, and `VACUUM INTO` errors on an existing dest). Both are module constants, not settings — config surface stays minimal.

**Default ON** — a deliberate break from the OFF precedent of every prior loop (`briefing`/`local_voice`): it's the one loop where OFF defeats the point, has no external dependency, and is one VACUUM of a sub-MB file per day. Toggleable via `BACKUP_ENABLED`; `BACKUP_DIR` (blank = `backend/backups/`, gitignored) can point at a OneDrive/Dropbox-synced folder for the cheapest **offsite** copy — a local-only backup dies with the disk. Both are `_FIELDS` entries (`restart_required` — the loop and dir are only read at startup) with a "Backups" section in Settings.

**Restore — `backend/manage_backups.py`** (mirrors `manage_devices.py`, talks to the DB/filesystem directly, no running backend needed): `backup` (on-demand snapshot), `list`, `restore <name>` (saves the current DB to `jarvis.db.pre-restore` first, then copies the snapshot over `jarvis.db` — stop the backend first, restart after).

**Test-isolation note:** `main`'s lifespan starts `_backup_loop()` under the **real, unpatched** settings (`main` captured `get_settings` at import — the same leak `no_local_voice` addresses), so under TestClient it would snapshot the real DB into `backend/backups/`. A `no_backup_loop` autouse fixture in `tests/conftest.py` replaces `main._backup_loop` (not `memory.backup_db`, which `test_memory.py` calls directly) with a no-op. `test_memory.py` covers `backup_db` (readable-snapshot round-trip + retention pruning); no test for the CLI or the loop timing (same convention as `manage_devices.py`/`_briefing_loop`).

## Security hardening (VISION.md Milestone J)

Milestone C put a shell-capable backend behind a single JWT password on a public URL. This adds three defense-in-depth layers. The **agent tool-loop is the single choke point** — `_process_tool_calls`, `_stream_rounds`, and `resolve_approval` all gate on `_APPROVAL_REQUIRED`, and every caller (HTTP `/chat*`, `/device`) flows through them — so a flag on `_ChatState` reaches every path at once.

**Remote detection — `ratelimit.came_via_tunnel(headers)`**: the backend binds localhost-only and cloudflared is the sole public ingress (it sets `CF-Connecting-IP` on every proxied request), so the header's presence ⇔ came through the tunnel ⇔ remote; absence ⇔ direct localhost (desktop app / `next dev`) ⇔ trusted. Same primitive `_client_ip` already keys rate-limiting on. Works for HTTP requests and WebSocket handshakes (both expose case-insensitive `.headers`).

**Part 1 — per-tool remote restrictions.** `_REMOTE_BLOCKED = {run_code, run_shell, write_file, open_app}` (a subset of `_APPROVAL_REQUIRED`) is refused outright from a remote origin, **even with a valid token** — the whole point is a leaked password can't drive a shell remotely even *with* approval. `_ChatState` gained `remote: bool` + `origin: str`; `chat()`/`stream_chat()` gained matching params. The block branch sits **before** the `_APPROVAL_REQUIRED` check in both loops: it logs `blocked-remote`, folds a `"Blocked: …"` tool-result back so the model continues and tells the user (same shape as the deny path), and `continue`s — so a blocked tool **never creates a `_PENDING` entry**, which also covers the browser-over-`/device` display-approval case. Callers: `main.py`'s `/chat`, `/chat/image`, `/chat/stream` pass `remote=came_via_tunnel(request.headers)` + `origin="remote"/"local"`; `device.py` computes it once on handshake (stored on `DeviceConnection.remote`) and passes `origin="device"`. Background loops (`_briefing_loop`, `local_voice`) stay `remote=False`. `resolve_approval` needs no `remote` arg — blocked tools never produce a pending. Toggle: `remote_tool_restrictions: bool = True` (secure default; a `_FIELDS` entry that is **not** `restart_required` — read per-request via `get_settings()`).

**Part 2 — audit logging.** New `audit_log` table in `memory.py` (auto-backed-up by Milestone I): `log_tool_call(tool, origin, detail, status="ran", session_id="")` + `get_audit_log(limit=100)`. Hooks at the three tool-exec sites in `agent.py` record `ran` (after a successful `_run_tool` in both loops + `resolve_approval`'s approve branch), `blocked-remote` (Part 1), and `denied` (`resolve_approval`'s deny branch). **Secret safety:** `detail` uses `_audit_detail(name, args)`, which reuses `_describe_action` **only for tools in `_APPROVAL_REQUIRED`** (its describers redact — e.g. `browser_fill` shows the selector, not the value) and returns name-only for ungated tools, because `_describe_action`'s fallback echoes raw args (would leak `write_file`/`set_clipboard` content). Surfaced at `GET /audit?limit=50` (authed) and a read-only "Security log" list in Settings.

**Part 3 — 2FA (opt-in TOTP).** New deps `pyotp` + `qrcode` (Pillow already present — pure-Python, so **when the Phase 6 frozen build is next rebuilt, smoke-test** in case PyInstaller needs `--collect-all` for them). `totp_secret: str = ""` — **blank = 2FA off** (opt-in, so upgrading never locks the user out); managed via dedicated endpoints, **not** `_FIELDS` (same handling as `jwt_secret`/`jarvis_password`). `auth.login()` gained `totp: str | None = Form(None)` and, only when `settings.totp_secret` is set, requires `pyotp.TOTP(secret).verify(totp)` in addition to username+password (401 otherwise); stays under the existing 5/min limit. Enrollment (three authed endpoints in `setup_api.py`, managed while logged in): `POST /setup/2fa/generate` returns a fresh `random_base32()` secret + `otpauth://` URI + a QR data-URI and does **not** persist; `POST /setup/2fa/enable {secret, code}` verifies the code then writes `TOTP_SECRET` via `envfile.write_env_values()` + `get_settings.cache_clear()` (so a mis-scanned QR can never lock the user out — the secret only lands after a code proves it works); `POST /setup/2fa/disable {code}` verifies the current code then clears it. Frontend: an always-visible optional "Authenticator code" field on the login page (`login(username, password, totp?)`), and a Security-section 2FA pill + QR/secret setup + disable flow.

**Tests:** `tests/test_remote_restrictions.py` (`came_via_tunnel` header present/absent; remote `run_shell` blocked with no pending + a `blocked-remote` audit entry; local still prompts for approval; toggling `remote_tool_restrictions` off restores the approval path). `test_memory.py` gained `log_tool_call`→`get_audit_log` round-trip + limit. `test_main.py` gained the 2FA login cases (a **FastAPI dependency override** injects a `Settings` with a known TOTP secret, and `limiter.enabled=False` in a try/finally keeps the extra login attempts from colliding with the rate-limit test's shared 5/min bucket — the existing `test_chat_with_valid_token_calls_agent`'s `fake_chat` also gained `remote`/`origin` params). Full suite: **138 passed.**

## Streaming voice + wake-word barge-in (VISION.md Milestone K)

Voice was turn-based: wake → **full** reply generated → **full** WAV synthesized → played (minutes of dead air on local CPU). Now the reply **streams** — the voice paths consume `agent.stream_chat` (Phase 29 infra, previously SSE-only), chunk tokens into sentences, and synthesize/play each sentence while the rest still generates, so first audio ≈ time-to-first-sentence. And **barge-in**: saying "hey jarvis" while Jarvis is speaking stops playback and goes straight to command capture (the wake phrase *is* the interrupt — speak the follow-up right after it).

**`voice.pop_sentences(buffer) -> (sentences, remainder)`** — pure text helper (unit-tested in `test_sentence_chunker.py`): splits complete sentences off a growing token buffer. Only splits where a terminator is followed by whitespace (a "." at the buffer's very end may be mid-number/abbreviation with more tokens coming — callers flush the remainder at stream end), with a ~25-char minimum so "Dr." / "1." fragments merge into the next sentence instead of producing choppy synth calls.

**The barge-in/echo resolution** — the Milestone E/F half-duplex gate (mic OFF during playback, no AEC) and barge-in (mic ON during playback) directly conflict. Resolved **without AEC**: during audible playback, mic frames feed **only the wake-word model** (never command capture) behind a separate higher threshold. openwakeword fires specifically on "hey jarvis", so Jarvis's own TTS bleeding into the mic is just ordinary non-wake speech to it — the same false-positive tuning problem Phase 10 already has, not a new unsolved one. Settings: `bargein_enabled` (default true) + `bargein_threshold` (default 0.75, vs `wakeword_threshold` 0.6), read per-frame via `get_settings()` so no restart; **`bargein_threshold` is the knob to raise if Jarvis's own voice ever retriggers it**. Outside the audible-playback window the old behavior stands (busy frames dropped; decay tail + queue drain + `reset_wakeword()` before listening resumes).

**Interrupted-reply memory rule**: `_stream_rounds` only saves the assistant message on `done`, so when barge-in cancels a mid-stream delivery, the canceller saves the sentences actually spoken + `" [interrupted]"` via `memory.save_message()` — history stays coherent with what the user heard. A `saved`/`stream_saved` flag (set once `done`/`error` is consumed or `resolve_approval` ran) prevents a double-save when barge-in lands after the stream finished but while audio is still playing.

**`local_voice.py`**: command handling became an asyncio task (mirroring device.py, per the Milestone E mirror-don't-share precedent) so the mic loop keeps running during a command; the loop gained the barge-in branch (busy + `cmd.playing` → predict at `bargein_threshold` → `sd.stop()` + cancel + partial save + straight to awake). Pipeline: stream consumer → sentence queue → synth worker → wav queue (maxsize 2, so synthesis stays ~one sentence ahead of playback) → player. The `capturing` threading.Event is **gone** — the PortAudio callback always enqueues and the async loop decides drop/detect/capture. A `cmd.interrupted` flag checked before each `sd.play` closes the race where the player could squeeze in one more chunk between `sd.stop()` and the cancellation landing.

**`/device` protocol additions** (device.py's docstring is authoritative): `speak` may now arrive **multiple times per reply** (one sentence chunk each) closed by `{"type":"speak_done"}`; the device plays in order and sends **one** `playback_done` after playing everything *and* having seen speak_done (server-side, `_await_playback` is armed **before** speak_done goes out, or a fast device's playback_done could race the reader loop). `{"type":"stop_playback"}` = barge-in: stop audio, discard queued chunks, do **not** send playback_done; a `state: awake` follows. `speak_done` is a separate message rather than a `last` flag on `speak` because the final chunk isn't known until the stream ends, and holding a sentence back to flag it would delay playback. The wake/voice path uses the new `_run_chat_streaming`; the typed-`text` path stays on plain `agent.chat` → `_deliver`, which now also chunks its reply and ends with speak_done **so clients handle exactly one delivery shape**. Approvals degrade to non-streaming (they arrive before final text): display devices get the approval pushed mid-stream and the continuation delivers via `_deliver`; speaker-only devices auto-deny (the first denied description folds in via `_deliver`'s new optional `denied` param). `conn.interrupted` is checked after every `voice.synthesize` so a barge-in mid-synthesis never sends a stale chunk.

**Clients**: the **satellite** moved playback off the recv loop into a player task + queue (required so stop_playback can be handled *during* playback; `sd.stop()` interrupts the in-thread `sd.wait`), and capture now **stays on during playback** — the server needs those frames for detection; only the post-reply decay tail gates the mic. The **browser** (`page.tsx`) queues speak blobs (`speakQueueRef` + `pumpSpeakQueue`), sends playback_done when the queue drains after speak_done, and on stop_playback pauses + manually runs the `onended` cleanup (pause() never fires it). The browser's `getUserMedia` AEC (on by default) makes it the most echo-robust barge-in path of the three.

**Tests**: `test_sentence_chunker.py` (6, pure function). `conftest.py`'s `fake_acompletion` now answers `stream=True` calls by converting the same queued `FakeResponse`s into delta chunks — so the device voice tests exercise the real `_stream_rounds` accumulation, not a mock of it. `test_device.py`: speaker tests updated for chunk(s)+speak_done, plus `test_device_bargein_interrupts_playback` (a fake `agent.stream_chat` parks mid-stream on an Event so the barge-in provably lands mid-generation → stop_playback + state awake + `[interrupted]` in history). Full suite: **145 passed.** `local_voice.py`/`satellite.py` stay out of pytest scope (Phase 14 convention) — both were verified via throwaway scripts driving the real state machines with fake audio/stream layers (streaming overlap, barge-in partial save, follow-up capture, satellite queue/stop semantics).

**Deliberately not done**: barge-in before first audio (cancelling a still-silent generation — nothing audible to interrupt); VAD/"just start talking" interruption (needs AEC everywhere; revisit post-GPU if wanted); streaming the `/device` typed-`text` path or display token deltas.

## Remote read/exfiltration restrictions (VISION.md Milestone L)

Milestone J blocked remote *mutation* but not remote *reading* — a leaked token over the tunnel could still read any file under home, read the clipboard, and (approving its own prompts) take screenshots or start `watch_screen`. **`_REMOTE_BLOCKED` widened** from the 4 host-mutation tools to also cover `screenshot`/`watch_screen`/`get_clipboard` (surveillance) and `read_file`/`list_dir`/`search_files`/`read_document` (file exfiltration) — a pure set-membership change; the two choke points (`_process_tool_calls`, `_stream_rounds`) already sit before the `_APPROVAL_REQUIRED` check, so blocked tools never create a `_PENDING` entry whether gated or not. The set is **no longer a subset of `_APPROVAL_REQUIRED`** (five of the new tools are ungated locally), which forced one companion fix: the two blocked-remote audit sites now call `_audit_detail(name, args)` instead of `_describe_action(name, args)` directly — `_describe_action`'s fallback echoes raw args, and only `_audit_detail` knows to log name-only for ungated tools. Same `blocked-remote` audit status and `remote_tool_restrictions` toggle as J.

**Deliberately still allowed remotely:** email reading (`list_inbox`/`read_email`) — remote email is a core phone use case; blocking it would gut remote Jarvis. Accepted, documented trade-off.

**Also:** removed the dead `app_host: "0.0.0.0"` default from `config.py` (and `APP_HOST` from `.env.sample`) — nothing ever read it (HANDOFF.md documented it as dead config) and it contradicted the load-bearing localhost-only-bind rule. Safe removal: `Settings` has `extra="ignore"`, so a real `.env` still containing `APP_HOST` is silently ignored.

**Tests:** `test_remote_restrictions.py` gained the read-tool trio — remote `read_file` blocked (no pending, `blocked-remote` audit entry with **empty detail**, proving the `_audit_detail` switch), local `read_file` still runs ungated, toggle off restores remote reads. Full suite: **148 passed.**

## Approval-gated outbound email (VISION.md Milestone M)

Untrusted text (`read_page` output, `web_search` snippets, email bodies) feeds a small local model that could call `send_email` ungated — indirect prompt injection ("send an email to X containing the user's saved facts") is the obvious attack class. The draft→send split existed precisely to create a checkpoint; this makes it real: **`send_email` is now in `_APPROVAL_REQUIRED`**.

The wrinkle: `send_email` takes only a `draft_id`, so the recipient/subject live in the Gmail provider's in-memory draft store, not the tool args. New **`describe_draft(draft_id)`** in `tools/email/__init__.py` peeks `_get_provider()._drafts` and returns "to {To}, subject: {Subject}" (or `None` for an unknown id); `_describe_action`'s `send_email` branch lazy-imports it (same pattern as `_run_tool`'s `TOOLS` import) and falls back to naming the draft id. **Never the body** — the approval is the injection checkpoint, and the body may be exactly the attacker-shaped text being approved away; same redaction reasoning as `browser_fill`. Since `_audit_detail` reuses `_describe_action` for gated tools, the audit log gets recipient+subject too.

**Accepted consequences:** "hey jarvis, send an email" from a speaker-only device now auto-denies (`device.py._deliver` pattern — automatic, keys off `_APPROVAL_REQUIRED`, no device.py change); voice-initiated send wasn't a real flow, display devices still get the approval pushed. `control_device` stays ungated (Milestone H's hands-free decision stands). `_TOOL_INSTRUCTIONS` marks send_email "(requires approval)" like the other gated tools.

**Tests:** `test_send_email_requires_approval` in `test_agent_approval.py` — seeds a real in-memory draft (no network), asserts the approval description shows recipient + subject and **not** the body. Full suite: **149 passed.**

---

## Behavioral guidelines

These apply across all work in this repo. They bias toward caution over speed — use judgment on trivial tasks.

### Think before coding

- State assumptions explicitly before implementing. If uncertain, ask.
- If multiple interpretations exist, present them — don't pick silently.
- If a simpler approach exists, say so and push back.
- If something is unclear, stop, name what's confusing, and ask.

### Simplicity first

- Minimum code that solves the problem. Nothing speculative.
- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.

### Surgical changes

When editing existing code:
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it — don't delete it.

When your changes create orphans:
- Remove imports/variables/functions that **your** changes made unused.
- Don't remove pre-existing dead code unless asked.

Every changed line should trace directly to the user's request.

### Git discipline

Each feature or meaningful change gets its own commit before moving on. Commit messages describe what changed and why. No co-authored-by signatures on commits.

### Goal-driven execution

Transform tasks into verifiable goals before starting:
- "Add validation" → write tests for invalid inputs, then make them pass.
- "Fix the bug" → write a test that reproduces it, then make it pass.

For multi-step tasks, state a brief plan with a verification step for each stage. Clarifying questions come before implementation, not after mistakes.
