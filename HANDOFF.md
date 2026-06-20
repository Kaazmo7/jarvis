# Jarvis — Handoff Doc

Read this to get fully up to speed before doing anything else.

---

## What Jarvis Is

A personal AI agent — not a chatbot. It takes real actions (web search, memory, email, eventually computer control), remembers the user across sessions, and will eventually be accessible from any device. Inspired by Iron Man's Jarvis/Friday.

**Repo:** https://github.com/Kaazmo7/jarvis (private)
**Local path:** `C:\Users\dudle\Projects\jarvis`
**Platform:** Windows (native, not WSL) — Python 3.12, Node.js, Ollama all installed natively.

---

## Current Status

Phase 1 is fully built and verified end-to-end on Windows. Phase 2 (email) has Gmail working end-to-end, including a real test send to two external recipients. ProtonMail is not implemented (no Bridge available — see below). Phase 3 (computer control) is built and verified end-to-end against the real running backend, including the approval-gating flow, with a real browser click-through completed. Phase 4 (voice) is built and verified end-to-end in the real browser too. Phase 5 (remote access) was started, then explicitly paused by the user mid-session — see "Phase 5" section below for why and what's still in place. Phase 6 (desktop app) is built and verified end-to-end — a real Windows installer that produces a working Start Menu app, not just a dev-mode build. Phase 7 (memory summarization + personality) is built and verified. Phase 8 (PWA wrapper) was deferred as redundant with Phase 6. Phase 9 (proactive reminders) is built, with the storage/delivery mechanism verified directly against the running backend — see its section below for a caveat on browser-level notification verification. Phase 10 (always-listening voice) is built, with the wake-word model and WebSocket state machine verified directly against the running backend — see its section below for the same kind of live-browser-mic caveat. Phase 12 (HUD-theme UI redesign + per-message tool-use transparency) is built and verified live in a real browser — see its section below. Phase 13 (always-on tray + autostart) is built and verified live end-to-end — see its section below. Phase 14 (automated backend test suite) is built and verified — 24/24 tests pass, see its section below. Phase 16 (vision/multimodal input — image upload + screenshot tool) is built and verified live against the real running backend, see its section below. Phase 17 (browser-level read_page tool) is built and verified directly (bypassing the LLM); the live end-to-end chat test hit the pre-existing Known Issue instead of confirming the tool gets reliably chosen — see its section below. Phase 15 (calendar integration — self-hosted Radicale CalDAV) is built and verified end-to-end — see its section below. Phase 18 (task/todo management), Phase 19 (notes), Phase 20 (contacts), Phase 21 (Kokoro TTS), Phase 22 (screen monitoring), Phase 23 (local file search), and Phase 24 (browser automation) are all done — see their sections below.

| Phase | What | Status |
|---|---|---|
| 1a | Repo + structure + config + JWT auth | Done |
| 1b | `/chat` endpoint — LiteLLM multi-provider | Done |
| 1c | SQLite memory — facts + conversation history | Done, verified end-to-end |
| 1d | Web search — DuckDuckGo (no API key needed) | Done, verified end-to-end |
| 1e | Next.js chat UI — login + chat interface | Done |
| 2 | Email — Gmail done and verified (real send tested); ProtonMail pending Bridge | In progress |
| 3 | Computer control — run_code/run_shell/read_file/write_file/list_dir/open_app, with approval gating on risky ones | Done, verified end-to-end incl. real browser click-through |
| 4 | Voice — local Whisper STT + local Piper TTS, push-to-talk | Done, verified end-to-end incl. real browser click-through |
| 5 | Remote access | Paused — user wants an easier setup story than manual Tailscale before continuing |
| 6 | Desktop app — Electron + PyInstaller, real Windows installer | Done, verified end-to-end incl. installing and launching the real built installer |
| 7 | Memory summarization, memory.md export, JARVIS personality | Done, verified end-to-end |
| 8 | PWA wrapper | Deferred — redundant with Phase 6, see `CLAUDE.md` |
| 9 | Proactive reminders/scheduling | Done — storage/delivery verified directly; browser notification not visually confirmed, see below |
| 10 | Always-listening voice — `hey_jarvis` wake word, openwakeword | Done — wake-word model and WebSocket pipeline verified directly; live mic test not done, see below |
| 11 | Custom "Jarvis"-only wake word (no "hey") | Not started — needs training a model from scratch |
| 12 | UI redesign (HUD/sci-fi theme) + per-message tool-use transparency | Done, verified live in browser |
| 13 | Always-on background service — system tray + autostart | Done, verified live end-to-end |
| 14 | Automated test suite (backend, pytest) | Done — 24/24 tests pass |
| 15 | Calendar integration (CalDAV) — self-hosted Radicale, subscribable by local apps | Done, verified end-to-end |
| 16 | Vision/multimodal input — image upload + screenshot tool | Done, verified live against the real backend |
| 17 | Browser-level tool — fetch + read a specific page | Done, tool verified directly; live chat test hit the Known Issue instead, see below |
| 18 | Task/todo management — create_task, list_tasks, complete_task | Done — 39 tests pass |
| 19 | Notes system — create_note, list_notes, read_note, delete_note | Done — 39 tests pass |
| 20 | Contacts — create_contact, list_contacts, get_contact, update_contact, delete_contact | Done — 39 tests pass |
| 21 | Better voice — Kokoro TTS (bm_george), Piper fallback | Done — verified directly, 39 tests pass |
| 22 | Screen monitoring — watch_screen/clear_screen_watch, background asyncio loop | Done — state machine and tests verified; live vision blocked by missing llava model |
| 23 | Local file search / document Q&A — search_files, read_document | Done — verified directly; 39 tests pass |
| 24 | Browser automation — browser_navigate/click/fill/submit/get_text/close, Playwright, all approval-gated except browser_close | Done — verified directly; 40 tests pass |

**Both backend and frontend were left running at the end of the last session** (`localhost:8000` / `localhost:3000`) — check before starting new instances, you may get a port conflict.

---

## Known Issue — read this before debugging "broken" chat

**The current model (`llama3.1:8b` via Ollama) frequently calls a tool when it shouldn't, instead of just answering.** With 7 tools registered (web_search, save_fact, forget_fact, list_inbox, read_email, draft_email, send_email), even a plain "hello" can make it call `save_fact` or `web_search` for no reason, loop through all 3 tool-call rounds without ever producing text, and fall through to a hardcoded clean-failure message: *"I wasn't able to complete that — could you try rephrasing?"*

This was diagnosed thoroughly this session:
- It is **not** a bug in `web_search`, `memory.py`, or the email tools — all four were tested directly (bypassing the LLM) and work correctly.
- It is **not** the agent loop logic — that was hardened (see below) and is working as designed.
- A system-prompt instruction telling the model not to call tools unnecessarily was tried and **did not fix it**.
- It **is** `llama3.1:8b`'s tool-call judgment being unreliable once there are this many tools to choose from. Smaller/quantized local models are known to struggle here.

**Decision (accepted, don't re-litigate without new information): live with it for now.** The user plans to swap to a stronger model eventually (`LLM_PROVIDER`/`OLLAMA_MODEL` in `.env`, or switch to `claude`/`openai` — zero code changes needed either way). Don't sink more effort into prompting this specific model unless asked. If chat seems flaky, this is why — verify the underlying tool/feature directly (see "Direct tool testing" below) before assuming something is broken.

---

## Get It Running

### Prerequisites on Windows
- Python 3.12+, Node.js, Ollama all installed and on PATH (Ollama: `C:\Users\dudle\AppData\Local\Programs\Ollama\ollama.exe` if not on PATH)
- Ollama model pulled: `ollama pull llama3.1:8b` (not `llama3.2:1b` — see Key Decisions)
- `.env` already exists at the **project root** (`C:\Users\dudle\Projects\jarvis\.env`, gitignored) with real values filled in, including `GMAIL_EMAIL`/`GMAIL_APP_PASSWORD`. If it's missing, copy `.env.sample` and fill in — note `CORS_ORIGINS` must be JSON-list format (`["http://localhost:3000"]`), not a bare string, or the backend crashes on startup.

### 1. Backend

```powershell
cd C:\Users\dudle\Projects\jarvis\backend
.venv\Scripts\activate   # venv already exists; if not: python -m venv .venv && pip install -r requirements.txt
uvicorn main:app --reload
```

Backend runs at `http://localhost:8000`. Docs at `http://localhost:8000/docs`.

**Important:** run uvicorn from `backend/` as shown above — `config.py` resolves `.env` relative to its own file location (project root), not cwd, so this works regardless of where you launch it from. (This was a real bug earlier — see Bugs Fixed.)

### 2. Frontend

```powershell
cd C:\Users\dudle\Projects\jarvis\frontend
npm run dev   # node_modules and .env.local already exist; if not: npm install && cp env.local.sample .env.local
```

Frontend runs at `http://localhost:3000`. If you get a 404 on `/login` (or any route) that shouldn't be 404ing, it's a stale Turbopack cache — `rm -rf .next` and restart.

### 3. Test It (via the UI)

1. Open `http://localhost:3000`, log in with `admin` / `changeme`
2. "Remember that my name is Matthew" → should save it
3. "What is my name?" → should recall it
4. "Search for the latest AI news" → should call DuckDuckGo and summarize
5. Email: "list my inbox" / "read email 1" / "draft an email to X saying Y, then send it"

Expect occasional failures per the Known Issue above — retry or rephrase, or test the tool directly (next section) to confirm whether it's the model or an actual bug.

### Direct tool testing (bypass the flaky model)

To verify a tool works independently of the LLM's judgment, write a throwaway script in `backend/`, e.g.:
```python
import asyncio, sys
sys.path.insert(0, ".")
from tools.email import list_inbox
print(asyncio.run(list_inbox(5)))
```
Run with `.venv\Scripts\python.exe script.py`, then delete it. This is how every tool was verified this session — don't trust the chat UI alone to tell you whether a tool is broken.

---

## Architecture

```
frontend/          Next.js 16, TypeScript, Tailwind v4
  app/
    page.tsx       Chat interface (JWT-protected, session-aware)
    login/page.tsx Login form
  lib/
    api.ts         fetch wrappers for /auth/login and /chat. apiBase() derives
                    the backend origin from window.location instead of a fixed
                    localhost URL (kept from the paused Phase 5 attempt —
                    harmless for pure localhost use too).

backend/
  main.py          FastAPI app — CORS, rate limiting, /health /me /chat.
                    Runs localhost-only again (--host 0.0.0.0 was reverted
                    when Phase 5 paused). lifespan() still warns on startup
                    if JWT_SECRET/JARVIS_PASSWORD are still defaults.
  config.py        All env vars (pydantic-settings). .env path resolved from
                    __file__, not cwd — see Bugs Fixed.
  auth.py          JWT login + get_current_user dependency
  agent.py         LiteLLM calls, tool loop (3 rounds, fails clean on
                    exhaustion), system prompt with injected facts
  memory.py        aiosqlite — conversations + facts tables
  voice.py         Local Whisper STT + Piper TTS (Phase 4)
  tools/
    __init__.py    TOOLS registry {name: callable}
    search.py      DuckDuckGo search via `ddgs` package (not duckduckgo_search
                    — renamed upstream, breaking API change)
    computer.py    Placeholder — Phase 3
    email/
      base.py      EmailProvider abstract base (list_inbox/read_email/draft/send)
      gmail.py     GmailProvider — stdlib imaplib/smtplib, app password auth,
                    drafts held in-memory keyed by UUID (not Gmail's real
                    Drafts folder — simplest design, doesn't survive restart)
      __init__.py  Async tool wrappers + provider instantiation from config
```

---

## Key Decisions (don't relitigate without new information)

- **Python backend** — community consensus for AI agents, best LiteLLM/tool ecosystem
- **LiteLLM** — single interface for Claude, OpenAI, Gemini, Ollama. Swap provider via `LLM_PROVIDER` env var, nothing else changes
- **Ollama + llama3.1:8b** — local, no account. `llama3.2:1b` was tried first but its tool calling was unreliable (emitted tool calls as plain text, looped without ever producing a final answer); `llama3.1:8b` fixed that specific failure mode but introduced the "calls tools it shouldn't" issue above once the toolset grew. Still the practical floor for a local CPU model.
- **`ddgs`** not `duckduckgo_search` (renamed upstream) not Tavily — fully open source, no API key, no account
- **No Google Fonts** — removed from layout.tsx, system fonts only
- **JWT from day one** — single-user for now, designed for multi-device later
- **No OpenClaw** — had fundamental prompt injection flaws and deviant behavior
- **Email via IMAP/SMTP app passwords, not OAuth2** — OAuth2 isn't realistic for ProtonMail (no third-party OAuth for individual developers; Bridge is the only path) and is higher-maintenance for Gmail on a single-user project (unverified-app refresh tokens expire after 7 days). App passwords stored in `.env` like other secrets, never the real account password. (`CLAUDE.md`'s security rule was updated to reflect this — it used to say "must use OAuth2".)
- **Tool failures degrade, don't crash** — `_run_tool` in `agent.py` catches all exceptions and feeds the error back to the model as a tool result, rather than 502ing the whole request
- **Loop exhaustion fails clean, doesn't retry** — if the model never produces text within 3 tool-call rounds, `agent.py` returns a fixed apologetic message immediately rather than forcing another completion (an earlier attempt at the latter caused the model to hallucinate fake conversation turns from the tool-call-laden history)
- **No sandbox/path restriction on Phase 3 tools, approval gating instead** — the user explicitly wants unrestricted file/shell/app access ("literally anything"), so the safety mechanism is a Claude-Code-style approve/deny prompt on execute/mutate tools rather than confining them to a safe directory or container. Re-litigate only if the user wants to revisit the trade-off, not by unilaterally adding a sandbox later.
- **Piper, not ElevenLabs, for TTS** — the roadmap originally said ElevenLabs, but that needs a paid account/API key, conflicting with the "fully open source" preference. Switched to local Piper (MIT-licensed, no account) once this was flagged and confirmed with the user. `faster-whisper` for STT was already open-source-compatible and didn't need to change.
- **Voice is push-to-talk, not always-listening** — the user asked directly whether Phase 4 would lead to an always-listening background assistant. Answer: no, not yet — that needs a fundamentally different architecture (continuous capture + wake-word engine, realistically tied to the background-service/desktop-app direction discussed below, not something a browser tab does well). Push-to-talk now was a deliberate, explicit sequencing choice, not an oversight — don't "upgrade" it to always-listening without that conversation happening first.
- **`CORS_ORIGINS` stays an explicit allowlist, not a wildcard, even though this app's auth is Bearer-token (not cookie-based) and CORS isn't really load-bearing for its security model.** Considered relaxing it when planning Phase 5 since a remote address isn't known until that's set up, but that would contradict the existing documented decision ("only add origins you control") without a strong enough reason. Don't relax this without the user explicitly revisiting the trade-off.
- **`app_host`/`app_port`/`debug` in `config.py` remain dead config** — these settings exist but nothing reads them (uvicorn is launched via a plain CLI command, no `if __name__ == "__main__"` entrypoint). Surfaced during Phase 5 (briefly worked around with an explicit `--host 0.0.0.0` flag, since reverted along with the rest of that attempt — see Phase 5 section). Mentioned here so future-you doesn't assume changing `APP_HOST` in `.env` does anything (it doesn't).
- **Phase 5 (remote access) paused mid-build** — the user wants a single-person tool but found Tailscale's setup ceremony heavier than expected and asked to drop the phone-connection goal for now while the approach gets reconsidered. The backend's `--host 0.0.0.0` bind was reverted back to localhost-only as a result (no reason to widen exposure with nothing using it); the harmless pieces (dynamic frontend API base, weak-secret startup warning) were kept. See the Phase 5 section for the open question (Tailscale vs. tunnel-service trade-off) — don't resume building either direction without the user picking one first.

---

## User Preferences

- **Fully open source** — no accounts, no paid APIs, no external service sign-ups
- **Simple over clever** — minimum code that solves the problem
- **Commit per feature** — no co-authored-by signatures on commits
- **Security first** — the platform is meant to be exposed to the internet eventually
- **Ask before non-trivial changes** — present tradeoffs, don't pick silently, especially when something contradicts a previously documented decision

---

## How the Tool System Works

Tools are registered in `backend/tools/__init__.py`:
```python
TOOLS = {
    "web_search": web_search,
    "list_inbox": list_inbox,
    "read_email": read_email,
    "draft_email": draft_email,
    "send_email": send_email,
    "run_code": run_code,
    "run_shell": run_shell,
    "read_file": read_file,
    "write_file": write_file,
    "list_dir": list_dir,
    "open_app": open_app,
}
```

Tool schemas (for the LLM) live in `backend/agent.py` in `_TOOLS`. The agent loops up to 3 times to handle chained tool calls; if it exhausts all 3 without producing text, it fails clean (see Key Decisions). Memory tools (`save_fact`, `forget_fact`) are handled directly in `_run_tool`; everything else dispatches through the `TOOLS` registry. `_run_tool` catches exceptions from any tool call and returns them as an error string rather than crashing. Tools in `_APPROVAL_REQUIRED` (`run_code`, `run_shell`, `write_file`, `open_app`) don't go through `_run_tool` immediately — see Phase 3 below for the approval pause/resume mechanism.

Adding a new tool = add file in `tools/`, register in `__init__.py`, add schema to `_TOOLS` in `agent.py`. Be aware: adding more tools makes the small local model worse at deciding when to call them (see Known Issue) — this isn't a reason to avoid adding tools, just something to expect.

---

## Phase 2 — Email

Gmail is implemented via `GmailProvider` (`backend/tools/email/gmail.py`) using stdlib `imaplib`/`smtplib` with an app password — no extra dependencies. Verified this session: `list_inbox`, `read_email`, `draft_email`, and `send_email` all tested directly against the real account, including an actual send to two external Gmail addresses.

Drafts are held in-memory in the provider instance (not Gmail's actual Drafts folder) and keyed by a generated UUID; `send_email` looks the draft up by that id. Drafts don't survive a backend restart — acceptable for a single-user tool where draft → send happens in one session.

Requires in `.env`: `GMAIL_EMAIL`, `GMAIL_APP_PASSWORD` (generate at https://myaccount.google.com/apppasswords, requires 2-Step Verification), and IMAP enabled in Gmail settings (Settings → Forwarding and POP/IMAP → Enable IMAP).

ProtonMail is not implemented — the user doesn't have ProtonMail Bridge installed (required for IMAP access, and only available on paid Proton plans). Revisit once Bridge is set up; it would plug into the same `EmailProvider` interface (`backend/tools/email/base.py`) alongside Gmail.

---

## Phase 3 — Computer Control + Approval Gating

Six tools in `backend/tools/computer.py`: `run_code` (python/powershell via `subprocess.run`, no `shell=True`), `run_shell` (`cmd /c <command>`), `read_file`, `write_file`, `list_dir`, `open_app` (`cmd /c start "" <name>`, fire-and-forget `Popen`). `run_code`/`run_shell` enforce a 30s hard timeout (`TIMEOUT_SECONDS` in `computer.py`) — verified directly by running a 35s `Start-Sleep` and confirming it's killed at 30s.

No path/sandbox restriction was requested — these tools operate on any absolute path, same as a real shell would. The safety valve instead is **approval gating**: `run_code`, `run_shell`, `write_file`, and `open_app` (the execute/mutate tools) pause before running and require an explicit approve/deny from the user, mirroring Claude Code's permission-prompt model. `read_file`/`list_dir` are read-only and auto-run, same risk tier as `list_inbox`/`read_email`.

**Why this exists:** the project is meant to be exposed to the internet eventually behind a single shared password (see Security rules in `CLAUDE.md`). Unrestricted shell/code execution with no confirmation step would mean a compromised password = full machine access with no friction. This was a deliberate trade-off discussion with the user, not an assumption.

**How it works:** `agent.py`'s tool-call loop was refactored from a single `for _ in range(3)` loop into a resumable state machine:
- `_ChatState` — holds the session id, the in-flight `litellm` kwargs (mutated in place as tool results are appended), and a round counter.
- `_process_tool_calls(state, tool_calls)` — runs queued tool calls one at a time; safe ones execute immediately, the first risky one stops processing and returns a `ChatResult` carrying an `ApprovalRequest` (uuid + human description from `_describe_action`).
- `_PENDING: dict[str, _PendingApproval]` — module-level in-memory store (same pattern as the Gmail in-memory draft store) holding the paused state, the specific tool call, and any other tool calls still queued in that round.
- `resolve_approval(approval_id, approved)` — pops the pending entry, runs (or synthesizes a denial result for) the tool, appends the result, and resumes processing — which may hit another risky call in the same round (pauses again) or fall through to `_run_rounds` to let the model continue.
- `main.py` exposes this via `POST /chat/approve` (`{approval_id, approved}`), returning the same `ChatResponse` shape `/chat` does — which itself gained two optional fields (`approval_id`, `approval_description`) so the frontend can tell a normal reply apart from a pending approval.

**Known limitation (accepted):** `_PENDING` is in-memory only — a backend restart or a page refresh mid-approval loses the pending prompt with no recovery path. Same trade-off already accepted for Gmail drafts; revisit only if it becomes a real problem.

**Verified this session:**
1. Direct tool tests bypassing the LLM (per the established "Direct tool testing" convention below): `run_code`, `run_shell`, `write_file`/`read_file` round-trip, `list_dir`, `open_app("notepad")` (confirmed the real process appeared in `tasklist`), and the 30s timeout actually firing.
2. A monkeypatched unit test of the approval state machine itself (faked `litellm.acompletion` so it doesn't depend on whatever model is configured): safe + risky calls mixed in one round, approval executing the tool, denial blocking it (confirmed the file was never created).
3. Full end-to-end test against the real running backend (`ollama`/`llama3.1:8b`) via raw HTTP calls mirroring exactly what the frontend does: asked Jarvis to run a shell command, got back `approval_id` + description with nothing executed yet, approved it, got the real output back. The model then (per the existing Known Issue below) chained a second, hallucinated `write_file` call on a nonexistent path — the system correctly paused on that one too rather than ever auto-running it. Denied it; the model looped back to asking to run the shell command again (model flakiness, not a bug in the approval logic) — denied that too, which correctly exhausted the round budget and fell through to the existing clean-failure message.
4. Frontend: `npx tsc --noEmit` passes with no errors. **Update from a later session: the real browser click-through happened.** Approving a queued shell command worked correctly end-to-end; the model then chained a second, unapproved risky call which correctly paused again rather than auto-running (matches the test above) — confirms the UI path matches the HTTP-level behavior already verified.

---

## Phase 4 — Voice (Local Whisper STT + Local Piper TTS)

`backend/voice.py`: `faster-whisper` (`base` model, CPU, `int8` compute type) for STT, `piper-tts` (`en_US-lessac-medium` voice) for TTS. Both fully local, no account — replacing the originally-planned ElevenLabs TTS, which conflicted with the "fully open source" preference (see Key Decisions). Exposed as two authenticated endpoints, **not** agent tools: `POST /voice/transcribe` (multipart audio → `{"text": ...}`) and `POST /voice/speak` (`{"text": ...}` → raw WAV bytes). Keeping voice off the agent's tool list matters — that list is already at 13 tools and causing the documented model-flakiness Known Issue; voice is UI input/output, the model never needs to invoke it.

**Setup (manual, one-time, not code):**
```
cd backend
pip install -r requirements.txt   # adds faster-whisper, piper-tts
python -m piper.download_voices --data-dir voice_models en_US-lessac-medium
```
This creates `backend/voice_models/en_US-lessac-medium.onnx` (+ `.onnx.json`), gitignored. `faster-whisper` downloads its own model from Hugging Face on first use (cached under `~/.cache/huggingface`) — no separate step needed, but the first `/voice/transcribe` call after a fresh install will be slower while it downloads.

**No system `ffmpeg` needed.** `faster-whisper` ships with `av` (PyAV), which bundles its own ffmpeg libraries. Verified directly: real `webm/opus` audio (the format the browser's `MediaRecorder` actually produces) decodes and transcribes correctly with no `ffmpeg` on PATH.

**Frontend (`page.tsx`):** a **Mic** button next to the input uses `getUserMedia` + `MediaRecorder` — click to start, click again (now labeled **Stop**) to stop, which posts the recorded blob to `/voice/transcribe` and fills the input box (does **not** auto-send — same "review before acting" reasoning as the Phase 3 approval gating, just applied to STT-accuracy risk instead of destructive-action risk). Each Jarvis reply bubble has a small **play** link that calls `/voice/speak` and plays the returned WAV via a plain `new Audio(url).play()` — on demand, no auto-play.

**Bug found and fixed during manual testing:** `transcribeAudio`/`synthesizeSpeech` in `api.ts` didn't handle a `401` the way `postJson` (used by `/chat`) does — instead of clearing the stale token and redirecting to `/login`, they just threw a generic error, so an expired token surfaced as a confusing "Error transcribing audio" / "Error generating speech" instead of bouncing back to the login screen. Fixed by extracting `handleUnauthorized(res)` and calling it in all three request functions.

**Verified end-to-end in the real browser:** recorded real speech, got an accurate transcription into the input box (not auto-sent), sent it, and played a reply back through Piper. (One send during testing hit the pre-existing "I wasn't able to complete that" Known Issue — unrelated to voice, same local-model flakiness as always. A `bootstrap-autofill-overlay.js` console error during login is a browser extension issue, not part of this app.)

---

## Phase 5 — Remote Access (started, then paused)

Original goal: reach Jarvis from a phone over Tailscale, not just `localhost`. Built and verified the supporting code/config, then the user explicitly said to forget about the phone-connection part for now — Tailscale's per-device setup (install app, log into a linked account, repeat on each device) felt like more manual ceremony than it should for a single-person tool, and the user wants to reconsider the approach (e.g. a tunnel-based URL instead, or just better-automated Tailscale) before committing further. Recorded here so the next session has the full context instead of re-deriving it.

**What was built and verified, then partially reverted:**
1. Backend binding to `0.0.0.0` (confirmed via `netstat`, confirmed reachable on the LAN IP) — **reverted** back to localhost-only (`uvicorn main:app --reload`, no `--host`/`--port` flags) once the phone-access goal was dropped. No reason to widen LAN exposure with nothing using it.
2. Frontend already binds `0.0.0.0` by default (`next dev`, confirmed via research) — not a change, nothing to revert.
3. Frontend's API base URL (`frontend/lib/api.ts`) — was a fixed `localhost:8000` constant, now a function `apiBase()` deriving the origin from `window.location` at call time, falling back to `NEXT_PUBLIC_API_URL` if set. **Kept** — harmless for pure-localhost use, and the real `.env.local` had `NEXT_PUBLIC_API_URL` hardcoded (which would've silently overridden this), so that's commented out now too.
4. `main.py`'s startup warning if `JWT_SECRET`/`JARVIS_PASSWORD` are still `config.py` defaults (`.env` currently has `JARVIS_PASSWORD=changeme`) — **kept**, good practice independent of remote access.

**Open question for next time (not decided, don't assume an answer):** the user pushed back on Tailscale specifically as "super extra to set up" relative to "a linked account." Worth noting: Tailscale's actual per-device cost *is* "install + log into a linked account" — the genuinely manual part was the leftover plumbing I built around it (running `tailscale ip -4`, hand-pasting the result into `CORS_ORIGINS`). Discussed an alternative — a tunnel service (e.g. Cloudflare Tunnel) giving one stable URL with zero client-side app needed — but that trades Tailscale's private-mesh isolation (only logged-in devices can reach the machine at all) for "JWT password is the only gate, reachable by anyone with the URL." No decision made; this trade-off needs to be revisited explicitly with the user before building either direction further.

**Still true regardless of which approach is eventually chosen:** both `next dev` and `uvicorn --reload` are dev servers, not hardened for production — fine for personal use, but a separate future consideration either way.

---

## Phase 6 — Desktop App (Electron + PyInstaller)

Originally scoped as "background service via scheduled task" (auto-start backend, no manual `uvicorn`). The user rejected that mid-plan: **"Can we make it an exe like a real application? as If I have claude desktop installed or something like that"** — a real installer, Start Menu icon, double-click to launch, no terminal or Python venv visible at all. Rebuilt the plan around that.

**Framework choice: Electron, not Tauri.** Both need the identical "PyInstaller-bundled Python sidecar + webview" pattern, so the hardest part (bundling this backend) is identical risk either way. Electron needed zero new toolchain (project already has Node), is mature, and is literally what Claude Desktop itself uses — the user's own reference point. Tauri's installer-size/RAM advantage doesn't matter for a personal tool already running multi-GB local LLMs via Ollama.

**Built in four staged steps, each validated before moving to the next** (given real, named technical risk — PyInstaller bundling compiled/native deps like `ctranslate2`, `onnxruntime`, and PyAV's bundled ffmpeg is a known failure point):

1. **Backend bundled standalone with PyInstaller.** `backend/run_packaged.py` is the entrypoint (`uvicorn.run(app, host="127.0.0.1", port=8000)`). Built with `pyinstaller --onefile --name jarvis-backend --collect-all ctranslate2 --collect-all onnxruntime --collect-all av --collect-all litellm --collect-all tiktoken_ext --collect-all faster_whisper --collect-all piper backend/run_packaged.py`. Verified by running the resulting `.exe` standalone (no venv active) against `/health`, `/auth/login`, a real `/chat` round-trip through Ollama, `/voice/speak`, and `/voice/transcribe` — all passed.

   **Real bug found and fixed along the way:** `config.py` (`_ENV_FILE`) and `voice.py` (`_PIPER_MODEL_PATH`) both resolved paths via `Path(__file__).parent`, which breaks under PyInstaller — `__file__` resolves into the temp/`_internal` bundle directory, not the real project folder. `.env` silently fell back to class defaults (masked at first because `LLM_PROVIDER` happened to need checking specifically to notice — confirmed via a tiny standalone debug exe printing the resolved path). For `voice.py`, the failure mode was much more confusing: `PiperVoice.load()` raised `FileNotFoundError` for the missing model, but that exception occurred *inside* a `with wave.open(...)` block, so on unwind, `wave.Wave_write.close()` raised its own error ("# channels not specified") because the format was never set — and *that* secondary exception replaced the original in the traceback, surfacing as a misleading 502. Root cause confirmed via an isolated PyInstaller-bundled debug script that printed the actual resolved paths and existence checks at each step. Both files now special-case `if getattr(sys, "frozen", False):` to fall back to this machine's fixed absolute path — deliberate, since this stays a single-machine app, not designed for arbitrary install locations.

2. **Frontend exported as static.** `frontend/next.config.ts` → `output: "export"`. This app is fully client-rendered against a separate backend API (no Next.js server features in use), so nothing was lost. **Found during verification:** the static export's asset paths are root-relative (`/_next/...`), which break under `file://` — and App Router's client-side navigation also fetches RSC payloads via root-relative URLs, making `file://` loading fundamentally unreliable for an App Router export (not just an initial-load problem). Decided: serve the export over a local HTTP server inside Electron instead of `file://` — the standard, robust pattern for this combination.

3. **Electron shell.** New `desktop/` directory; `main.js` spawns the backend (dev: `python run_packaged.py`; packaged: the bundled exe via `extraResources`), serves the static export through a small built-in HTTP server, polls `/health` before creating the `BrowserWindow` (not a guessed timeout), and kills the backend on quit. Verified with a real native window — confirmed visually via screenshot, then drove the actual login form (after OS-level mouse/keyboard simulation proved unreliable due to Windows blocking `SetForegroundWindow` from a background process — worked around using `electron-builder`'s `webContents.executeJavaScript` to fill and submit the form directly in the renderer's own JS context).

   **Real bug found and fixed:** the window must load `http://localhost:3000`, not `http://127.0.0.1:3000` — the backend's `CORS_ORIGINS` allowlist (`["http://localhost:3000"]`) is origin-exact, and the two are different origins to the browser even on the same machine. The failure mode was non-obvious: the backend logged `200 OK` for the login POST (the request really did reach the server and succeed), but the browser silently blocked the page's JS from reading the response, surfacing only as a generic "Invalid username or password" in the UI with the real cause (`TypeError: Failed to fetch` + a CORS error) visible only in the renderer console.

4. **Real installer.** `desktop/package.json`'s `build` config drives `electron-builder` (NSIS target), bundling the Stage 1 backend exe and Stage 2 static export as `extraResources`. **Environment note:** building it needs Windows Developer Mode enabled once — `electron-builder` needs symlink permission to extract an unused macOS code-signing helper package even for a plain unsigned Windows build, and fails with "Cannot create symbolic link: A required privilege is not held by the client" otherwise. Verified for real, not just "build succeeded": ran the actual installer (`Jarvis Setup 1.0.0.exe /S`), confirmed it created `Jarvis.lnk` in the Start Menu and installed to `AppData/Local/Programs/jarvis-desktop`, then launched via that shortcut — the installed app spawned its bundled backend, served its bundled frontend, and landed on the real authenticated chat UI.

**Voice models are not bundled into the installer** — `backend/voice_models/` still needs the existing one-time `piper.download_voices` step on first run, same as dev. Keeps the installer smaller; revisit only if first-run setup friction becomes a real complaint.

---

## Phase 7 — Memory Summarization + Personality

**Memory:** decided to try conversation summarization before reaching for a vector store (the "no vector store" stack note was found to have never been deliberately reconsidered, just never revisited — reopened the question, chose to try the simpler approach first). Implementation needed one prerequisite fix first: `sessionId` in `page.tsx` is plain React state, never persisted to `localStorage`, so every page reload silently started a brand-new session — `get_history(session_id)` only ever saw messages from the current tab's lifetime, making any summarization meaningless. Raised this with the user along with the fix: collapse to a single continuous session (no per-tab/device separation — there's no "new chat" or conversation-list UI anyway). User's immediate, good pushback: wouldn't one continuous session bloat context forever? No — that's exactly what summarization prevents, and is why the two pieces were tackled together.

- `main.py`: `session_id = body.session_id or DEFAULT_SESSION_ID` (`"main"`) instead of a random uuid. No frontend changes needed — it already just relays back whatever `session_id` the backend returns.
- `memory.py`: new `summary` table (`session_id, content, last_summarized_id, updated_at`). New functions `get_summary`, `get_summary_cursor`, `save_summary`, `get_messages_since(session_id, after_id)`.
- `agent.py`: `_maybe_summarize(session_id, settings)` — once 10+ messages have aged past the most-recent-20 raw-history window (`_KEEP_RAW`/`_SUMMARIZE_TRIGGER`), folds them into the existing summary via a plain completion call (no `tools` kwarg — sidesteps the tool-calling Known Issue below entirely). Cursor-tracked so the same messages never get re-summarized. Called in `chat()` right after saving the user's message, before building the system prompt, so a freshly-updated summary is reflected in the same request that triggered it. `_build_system_prompt` now takes `session_id` and includes the summary alongside facts.
- **Verified directly** (same "bypass the flaky model" convention used elsewhere): a throwaway script seeded realistic fake conversation turns, confirmed summarization doesn't trigger too early, does trigger at the right threshold, doesn't double-summarize on a repeat call with no new aged-out messages, and that `get_history` stays unaffected (still last 20 raw). First attempt with meaningless placeholder text (`"message 0"`, `"message 1"`, ...) produced a useless summary ("there are no new messages") — not a bug, just garbage-in-garbage-out; re-tested with realistic content and got an accurate, coherent summary. Also found the model added an unwanted "Here's the updated summary:" preamble that would've leaked into the system prompt — fixed by explicitly instructing the summarization prompt to reply with only the summary text, no preamble.

**`memory.md` export:** a new ask mid-session — an auto-generated, human-readable `backend/memory.md` (gitignored) showing current facts + the rolling summary, written by `memory.export_memory_md(session_id)` every time the system prompt is built. SQLite stays the real source of truth; explicitly **not** meant to be hand-edited or parsed back in — confirmed this scope with the user before building (the alternative — markdown as the actual source of truth — was considered and rejected as more fragile for no real benefit here).

**Flagged, not fixed:** `memory.py`'s `_db_path()` (and the new `_MEMORY_MD_PATH`) use the same `Path(__file__).parent`-relative pattern that broke under PyInstaller in Phase 6 (fixed there in `config.py`/`voice.py`, not here — out of scope, Phase 7 doesn't touch the packaged desktop app). Revisit if the packaged app ever needs Phase 7 features.

**Personality:** `_BASE_SYSTEM_PROMPT`'s opening lines (previously "direct, efficient, capable") replaced with a more concrete JARVIS persona — drafted from specific recognizable traits (formal "sir" address, dry understated wit delivered straight, calm/precise even when reporting problems, voices disagreement once then complies rather than re-litigating) rather than vague adjectives or verbatim movie quotes (deliberately avoided embedding literal film dialogue — risk of the model parroting specific lines out of context). User reviewed the exact drafted text before it went in and approved as-is. Verified directly against the running model via a raw completion call with no tools (bypassing the tool-calling flakiness): produced "I am functioning within normal parameters, sir." for a greeting, and a dry, in-character pushback ("That's a rather... drastic approach, sir.") when asked about something unwise.

---

## Future Direction — Background Service / Any-Device Access

The user's longer-term vision: Jarvis should run continuously in the background (like a desktop app, e.g. Claude Desktop) and eventually be reachable from a phone, not something you manually start in a terminal. The desktop-app half of this is now **built** (Phase 6, above — Electron + a real Windows installer, not just a PWA or scheduled task, per the user's explicit "make it an exe like a real application" redirect). The phone-reachability half is still open:
- Phase 5 (remote access, paused — see above) is still the natural path for phone access, now pointed at the Phase 6 desktop app's same backend rather than a PWA.
- Explicitly **not** the same thing as "always-listening voice" (see Key Decisions) — always-listening needs this background-service foundation, but building the foundation doesn't imply always-listening should follow automatically; that's a separate decision.
- Sequencing decision so far: the user chose to do Phase 4 (push-to-talk voice) before any of this, rather than building the background-service foundation first.

This is now formalized into Phases 8–10 below (Phase 6 and Phase 7 have both graduated from "planned" to "done") — this section stays as the narrative "why," the table in `CLAUDE.md` and the breakdown below are the concrete "what."

---

## Phase 8 — PWA Wrapper (Deferred)

Decided before any implementation started: a PWA's main benefit (installable, app-like UI) is now redundant with Phase 6's real Electron installer on this same machine. The only genuinely new value a PWA would add — installing on a *phone* — needs Phase 5 (remote access, paused) resolved first, since a phone can't usefully install something pointing at `localhost`. Recorded in `CLAUDE.md`; revisit only once Phase 5 is decided.

---

## Phase 9 — Proactive Reminders/Scheduling

**Delivery design:** rejected a backend timer loop, WebSocket, or Electron-main-process/IPC approach in favor of the simplest option — the frontend (`page.tsx`) polls `GET /reminders/due` every 30s and fires a standard Web Notification (`Notification` API) for whatever's returned. This works in both a plain browser tab (dev) and Electron's renderer (Chromium-based) with zero Electron-specific code, since Phase 8 was deferred and the renderer keeps running as long as the app isn't fully quit (even minimized). `memory.get_due_reminders()` marks rows delivered in the same call that returns them — no separate ack endpoint, accepted as fine for a personal tool (a crash between fetch and notification just means a missed reminder, not a real failure mode worth guarding against).

**Creation design:** three new agent tools — `create_reminder`, `list_reminders`, `cancel_reminder` — handled inline in `agent.py`'s `_run_tool`, same tier as `save_fact`/`forget_fact` (not approval-gated, matches the existing pattern for `memory.py`-backed tools rather than adding a new `tools/` module).

- `memory.py`: new `reminders` table (`id, message, fire_at, delivered, created_at`, no `session_id` — reminders aren't session-scoped, consistent with Phase 7's single-relationship model). New functions `create_reminder`, `list_reminders`, `cancel_reminder`, `get_due_reminders`.
- `agent.py`: three new tool schemas; `_build_system_prompt` now includes `f"Current date and time: {datetime.now().isoformat()}"` so the model can resolve relative phrasing ("in 30 minutes," "tomorrow at 9am") into an absolute timestamp itself.
- `main.py`: `GET /reminders/due`, same auth/rate-limit pattern as every other endpoint.
- `frontend/lib/api.ts` / `page.tsx`: `getDueReminders` wrapper + a 30s-interval `useEffect` that requests `Notification` permission once and fires a notification + appends a chat message for each due reminder.

**Real bug caught before testing:** the first draft of `get_due_reminders()` compared `fire_at <= CURRENT_TIMESTAMP` in SQL. SQLite's `CURRENT_TIMESTAMP` is UTC and space-separated (`2026-06-18 16:00:00`); the model is told to produce local-time, `T`-separated ISO strings (`2026-06-18T16:00:00`). Lexicographic string comparison between those two formats is wrong (`' '` sorts before `'T'`), so reminders would have compared incorrectly — and the timezone itself would also be wrong (UTC vs. local). Fixed by computing the "now" comparison value in Python (`datetime.now().isoformat()`) in the exact same format the model produces, never touching SQLite's `CURRENT_TIMESTAMP` for this.

**Verification:** a direct script test (bypassing the model) confirmed create → due-detection → non-redelivery → cancel → list all behave correctly. Re-verified the same sequence against the real running backend over HTTP (`curl` against `/reminders/due` with a real JWT), including confirming a delivered reminder isn't returned twice. **Not independently confirmed:** the actual browser-side `Notification` firing — an attempt to drive this with simulated mouse/keyboard input hit the same Windows foreground-window-stealing issue documented in Phase 6 (clicks landed on the wrong window instead of the browser's login form), so this was abandoned rather than risk further stray input. The frontend code type-checks cleanly and follows the same `useEffect`/polling conventions already used elsewhere in `page.tsx`; confidence in it is based on code review, not a visual browser confirmation. If you want to confirm it yourself: both dev servers were left running (`localhost:3000` / `:8000`), just log in and wait for a scheduled reminder.

---

## Phase 10 — Always-Listening Voice (Wake Word)

**Wake-word engine decision:** chose `openwakeword` over Picovoice Porcupine specifically to preserve the no-account precedent Phase 4 set (Piper over ElevenLabs) — the user's explicit constraint was "no cloud/third-party service," not "no continuous audio." Confirmed directly: the user is fine with the mic streaming continuously to the (local) backend; the actual requirement is "only respond when addressed," not "audio never leaves the renderer." Honest downsides of openwakeword were surfaced before building: its pretrained models are trained mostly on synthetic TTS speech rather than large real-voice datasets (higher false-accept/false-reject rate than commercial engines), it has no echo cancellation (Jarvis's own spoken replies near the mic could plausibly confuse detection), it's a much smaller open-source project, and tuning was expected to need at least one real-world round after the first live test.

**Wake phrase:** only `hey_jarvis` exists as a pretrained model (the full official list is `alexa`, `hey_mycroft`, `hey_jarvis`, `hey_rhasspy`, `timer`, `weather`) — a bare "Jarvis" wake word would need training a custom model from scratch (synthetic speech generation + classifier training), which the user explicitly deferred to a new **Phase 11**, not attempted here.

- `backend/voice.py`: `_wakeword()` (cached, same pattern as `_whisper()`/`_piper()`) loads `hey_jarvis_v0.1.onnx` via `inference_framework="onnx"` (the library's `tflite` default isn't usable — no tflite runtime is installed in this venv, only `onnxruntime`). `predict_wakeword()`/`reset_wakeword()` wrap it. New `transcribe_pcm()` feeds raw PCM directly to the existing whisper model as a normalized float32 array (no temp-file round-trip, unlike the webm-blob push-to-talk path).
- `backend/auth.py`: extracted `verify_token(token, settings)` out of `get_current_user`'s body — needed because a browser `WebSocket` can't set an `Authorization` header, so auth for the new endpoint comes from a `?token=` query param instead, verified with the same logic.
- `backend/main.py`: new `GET /voice/listen` WebSocket. Per-connection state machine (`listening` → `awake` → `processing` → back to `listening`), entirely in-memory: feeds 16kHz mono int16 PCM frames into the wake-word model while listening; on detection, buffers audio and watches RMS-energy silence (~1.2s, or an 8s safety cap) to know the command finished, then runs `transcribe_pcm()` and sends the transcript back — or silently returns to `listening` on an empty transcript, guarding against false wake-word triggers on background noise producing junk messages.
- `frontend/public/pcm-worklet.js`: new `AudioWorkletProcessor` that buffers mic samples into the 1280-sample (80ms) frames openwakeword expects before posting to the main thread. `page.tsx` converts each frame to int16 PCM and sends it as a binary WebSocket frame; `AudioContext` is requested at 16kHz directly so the browser/OS handles resampling, no manual resampling math needed.
- `page.tsx`: new "Always Listen" toggle next to the existing push-to-talk Mic button (new mode, not a replacement). The shared "send a message and handle the response" logic was extracted from `handleSubmit` into `sendUserMessage()` so the wake-word path can reuse it exactly rather than duplicating it. A `handleWakeTranscriptRef` (always reassigned to the latest closure via a plain `useEffect`) is what the WebSocket's `onmessage` calls — needed because the socket and its handlers are set up once when always-listening starts, so without this indirection they'd close over stale `loading`/`pendingApproval`/`sessionId` values from that moment instead of the current render's. Only for this wake-word-triggered path, Jarvis's reply auto-plays via the existing TTS flow (`handleSpeak`) — the one deliberate exception to Phase 4's "TTS playback is always manual," scoped narrowly to the hands-free loop where auto-play is the entire point.
- `requirements.txt`: added `openwakeword` + `numpy` (numpy was already a transitive dependency via `faster-whisper`/`ctranslate2`, now used directly).
- One-time model download (same convention as Piper's `piper.download_voices` step): `python -c "from openwakeword.utils import download_models; download_models(['hey_jarvis'], target_directory='voice_models')"` from `backend/`.

**Real bug caught before testing:** identical in spirit to the Phase 9 timestamp bug — almost reused SQLite/library defaults that would have silently broken across formats. Caught early through deliberate verification, not from a live failure.

**Verification:**
- **Part A (wake-word model):** verified directly — synthesized "Hey Jarvis" and several unrelated phrases via the existing Piper TTS, fed them through the loaded model. Real phrase scored ~0.99–0.998; unrelated phrases scored ~0.0; a deliberately confusable near-miss phrase ("Javis hey Jarviss") scored ~0.50 — informed setting `WAKEWORD_THRESHOLD = 0.6`, comfortably above the near-miss and below the real hit. `transcribe_pcm()` verified against a known synthesized phrase.
- **Part B (WebSocket state machine):** verified directly with a Python WebSocket test client streaming a synthesized "hey jarvis ... command" PCM file in chunks against the real running backend — confirmed `awake`/`processing`/`transcript` messages arrive in the right order with the right text. One false alarm during this: the test initially appeared to fail with no transcript ever arriving, but the server log (once stdout buffering — `python -u` — was enabled to actually see it) showed the backend transcribed correctly; the test client itself was just closing the connection before the real whisper-inference latency had elapsed. Fixed the test's wait time, not the implementation — a test-harness bug, not a product bug.
- **Part C (frontend):** type-checked and lint-clean (one pre-existing, unrelated lint warning on line 44 noted but not touched — Phase 1's token-loading effect, not something this phase introduced). **Not independently confirmed:** the actual live "say hey jarvis into a real microphone in the browser" loop — there's no way to inject fake microphone audio into a real `getUserMedia()` stream without external tooling, and Phase 9 already established that simulated OS-level clicks are unreliable in this environment. This needs your hands-on test, and given the honest downsides above (synthetic-data-trained model, no echo cancellation), expect to need at least one round of tuning `WAKEWORD_THRESHOLD`/`_SILENCE_RMS_THRESHOLD`/`_SILENCE_FRAMES_TO_STOP` in `main.py`/`voice.py` after trying it live.

---

## Phase 11 (planned, not yet started)

- **Phase 11 — Custom "Jarvis"-only wake word.** Phase 10 uses the pretrained `hey_jarvis` model since that's the closest thing openwakeword ships out of the box; the user wants the wake word to just be "Jarvis" (no "hey"), which doesn't exist pretrained. Getting there needs training a custom model from scratch — generating synthetic speech samples of "Jarvis" across many voices/accents and training a classifier on them — a real separate effort, deliberately deferred rather than folded into Phase 10's already-large scope.

---

## Phase 18 — Task/Todo Management

**Problem solved:** Reminders are time-triggered ("remind me at 3pm") — tasks are completion-tracked ("add this to my to-do list", "what's left on my list", "mark X done"). Different mental model, different storage — the existing `reminders` table is the wrong place for tasks that have no due date and live until explicitly completed.

**Decision made:** Kept simple — `status` is `pending`/`done` only, no priority levels or due dates. Same inline-`_run_tool` pattern as reminders; no new `tools/` module. Completed tasks stay in the DB queryable as `done`; they're not deleted.

- `memory.py`: new `tasks` table (`id`, `title`, `description`, `status`, `created_at`, `completed_at`). `create_task`, `list_tasks(status="pending"|"done"|"all")`, `complete_task` — the last only matches `status = 'pending'` rows so calling it twice returns `False` the second time, matching `cancel_reminder`'s pattern.
- `agent.py`: 3 new inline handlers in `_run_tool` (after `cancel_reminder`), 3 new schemas in `_TOOLS` (before `screenshot`), one sentence appended to `_TOOL_INSTRUCTIONS`.
- No new `tools/` module, no new `requirements.txt` entries, not in `_APPROVAL_REQUIRED`.

**Verified:** 30/30 tests pass (3 new memory tests + 1 new agent test). Direct tool round-trip: `create_task` → `list_tasks` → `complete_task` → `complete_task` again (returns `False`) → `list_tasks(status="done")` — all correct.

---

## Phase 19 — Notes System

**Problem solved:** `facts` is key-value, max a sentence or two, injected into every prompt. There's nowhere to store longer-form content — meeting minutes, a research snippet, a multi-paragraph idea — without bloating every subsequent system prompt.

**Decision made:** 4 tools (`create_note`, `list_notes`, `read_note`, `delete_note`) rather than 5 (dropped `update_note` since `create_note` upserts, same as `save_fact`). Notes are fetched on-demand via `read_note`, never injected into the system prompt — intentional to avoid context bloat for long bodies.

- `memory.py`: new `notes` table (`id`, `title` UNIQUE, `body`, `created_at`, `updated_at`). `create_note` upserts on title conflict (same pattern as `save_fact`). `list_notes` returns titles only ordered newest-first. `read_note(title)` returns body or `None`. `delete_note(title)` returns `True`/`False`.
- `agent.py`: 4 inline handlers in `_run_tool` (after `complete_task`), 4 schemas in `_TOOLS` (before `screenshot`), one sentence appended to `_TOOL_INSTRUCTIONS`.
- No new `tools/` module, no new `requirements.txt` entries, not in `_APPROVAL_REQUIRED`.

**Verified:** 33/33 tests pass (2 new memory tests + 1 new agent test). Direct round-trip: create → list → read → upsert → read (updated) → delete → delete again (False) → read missing (None) — all correct.

---

## Phase 20 — Contacts

**Problem solved:** `save_fact` can hold "Alice's email is alice@example.com" but there's no structure — can't list all contacts, can't pull everything known about a person, can't update one field without rewriting the whole entry.

**Decision made:** `create_contact` creates only (returns False on duplicate name, no upsert — callers use `update_contact` for modifications). `update_contact` supports partial updates via dynamic SQL (only the fields explicitly passed are changed, rest unchanged). 5 tools total.

- `memory.py`: new `contacts` table (`id`, `name` UNIQUE, `email`, `phone`, `relationship`, `notes`, `created_at`, `updated_at`). `create_contact` returns `False` on duplicate (catches unique constraint, no exception surfaces). `update_contact` builds dynamic `SET` clause from non-None kwargs. `list_contacts` returns name + relationship only; `get_contact` returns all fields.
- `agent.py`: 5 inline handlers in `_run_tool` (after `delete_note`), 5 schemas in `_TOOLS` (before `screenshot`), one sentence appended to `_TOOL_INSTRUCTIONS`.
- No new `tools/` module, no new `requirements.txt` entries, not in `_APPROVAL_REQUIRED`.
- Existing facts about people are not migrated — they stay as-is.

**Verified:** 37/37 tests pass (3 new memory tests + 1 new agent test). Direct round-trip: create → duplicate create (False) → list → get → partial update (phone only, email unchanged) → delete → get missing (None) — all correct.

---

## Phase 21 — Better Voice (Kokoro TTS)

**Problem solved:** Piper (`en_US-lessac-medium`) was functional but noticeably robotic for conversational use. Kokoro (`kokoro-onnx`) is a higher-quality neural TTS — fully local, ONNX-based, Apache 2.0 — same "no account, no API key" criterion Phase 4 established when it chose Piper over ElevenLabs.

**Decision made:** Voice chosen: `bm_george` (British male — thematically appropriate for Jarvis, hardcoded as `_KOKORO_VOICE` constant in `voice.py`, not a config setting). Piper stays in `requirements.txt` and `voice.py` as a fallback for when Kokoro model files aren't downloaded, consistent with the project's graceful-degradation convention for optional model files.

**Implementation — `backend/voice.py` only (no other code files changed):**
- `from kokoro_onnx import Kokoro` added at top (alongside existing `from piper import PiperVoice`, which stays for the fallback path).
- `_KOKORO_MODEL_PATH`, `_KOKORO_VOICES_PATH`, `_KOKORO_VOICE` constants added after `_PIPER_MODEL_PATH`.
- `_kokoro()` — `@lru_cache` loader, same pattern as `_whisper()`/`_piper()`/`_wakeword()`. Never called if Kokoro model files are absent.
- `_samples_to_wav(samples, sample_rate)` — converts Kokoro's `float32` output (samples in `[-1, 1]`, 24000 Hz sample rate) to WAV bytes via `io.BytesIO`, no temp file (cleaner than the Piper path).
- `_synthesize_sync()` — checks `_KOKORO_MODEL_PATH.exists() and _KOKORO_VOICES_PATH.exists()` at call time; if true, uses Kokoro; otherwise falls through to the existing Piper path unchanged.
- `synthesize(text) → bytes` (the async wrapper) and everything in `main.py` are unchanged.
- `requirements.txt` gained a `# Phase 21` section: `kokoro-onnx>=0.5.0`. `piper-tts` line untouched.

**Model download (one-time, same convention as Piper/openwakeword):**
```powershell
# From backend/
Invoke-WebRequest -Uri "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx" -OutFile "voice_models\kokoro-v1.0.onnx" -UseBasicParsing
Invoke-WebRequest -Uri "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin" -OutFile "voice_models\voices-v1.0.bin" -UseBasicParsing
```
Files: `kokoro-v1.0.onnx` (~325 MB) + `voices-v1.0.bin` (~28 MB). Both gitignored (inside `backend/voice_models/`). An `int8` quantized model (`kokoro-v1.0.int8.onnx`, ~88 MB) exists at the same release URL if memory is a concern — swap the filename constant in `voice.py`.

**PyInstaller note (future Phase 6 rebuild):** the existing pyinstaller command in `CLAUDE.md` will need `--collect-all kokoro_onnx --collect-all espeakng_loader --collect-all phonemizer` added. Not done in this phase — no installer rebuild was needed.

**Verified:**
1. Direct synthesis test bypassing the server: `_synthesize_sync("Good morning, sir.")` returned 182,316 bytes of valid WAV audio with the Kokoro path.
2. Fallback test: with `kokoro-v1.0.onnx` temporarily renamed, the same call returned 48,684 bytes via the Piper path with no error.
3. `pytest` — all 37 backend tests pass (voice.py has no automated tests per Phase 14's scope decision; the regressions that matter are the agent/memory/main tests).
4. Audio quality: noticeably more natural than Piper — confirmed by playing the output WAV directly.

---

## Phase 22 — Screen Monitoring

**Problem solved:** Phase 16 added on-demand screenshots as a one-shot agent tool. A different use case is periodic autonomous checking — "tell me when my build finishes", "alert me if an error appears on screen". That needs a background loop, not a one-shot tool call invoked per-message.

**Decision made:** one watch at a time, in-memory, one-shot semantics (fires once then clears itself). Minimum 300s interval enforced — vision inference on CPU takes 2–4 min; a shorter floor would queue up checks faster than they complete. Alert delivery reuses `memory.create_reminder()` so the existing `/reminders/due` frontend polling path delivers the notification with zero new endpoints or frontend changes. `watch_screen` is approval-gated (persistent background desktop surveillance warrants a confirm step); `clear_screen_watch` is not.

**Implementation — `backend/agent.py` + `backend/main.py` only:**
- `_SCREEN_WATCH: dict | None` — module-level state (`{condition, interval_seconds, last_checked}`). `_set_screen_watch()` wraps the `global` assignment so multiple `global` declarations across branches (a Python SyntaxError if the name was used before the declaration elsewhere in the same function) don't cause an error.
- `watch_screen` added to `_APPROVAL_REQUIRED`. `_describe_action()` reports the clamped interval in the approval description.
- `_check_screen_condition(condition, image_b64, settings)` — direct `litellm.acompletion()` call with the vision model (same `_resolve_model(settings, has_image=True)` path Phase 16 uses). Prompt: "Answer only YES or NO: Is the following condition currently true or visible on screen?"
- `_screen_monitor_loop()` — asyncio coroutine that sleeps 10s between ticks. When a watch is active and the interval has elapsed, captures a screenshot via `tools.computer.screenshot`, calls `_check_screen_condition`, and on YES clears the watch and fires `memory.create_reminder(f"Screen alert: {condition}", datetime.now().isoformat())`.
- `start_screen_monitor()` — called in `main.py`'s `lifespan()` after `memory.init_db()`, stored on `app.state.screen_monitor`, cancelled and awaited in teardown.
- `clear_screen_watch` inline handler in `_run_tool`, not gated.
- `conftest.py`'s `clear_pending` autouse fixture also resets `agent._SCREEN_WATCH = None`.
- New tests: `test_watch_screen_requires_approval` (`test_agent_approval.py`) and `test_clear_screen_watch_runs_inline` (`test_agent_chat.py`).

**Verified:** 39/39 tests pass (37 existing + 2 new). Vision call chain reaches the Ollama API correctly (screenshot captured, Pillow image conversion succeeded); the call fails only because `llava` is not pulled — same pre-existing gap as Phase 16's `screenshot` tool. `ollama pull llava` is required before screen monitoring will fire alerts in practice.

---

## Phase 23 — Local File Search / Document Q&A

**Problem solved:** Phase 3's `read_file` reads one specific file at a known path. There was no way to search across many files, find which file contains something, or extract text from a PDF without knowing its exact path.

**Decision made:** keyword search only — no embeddings, no vector store (consistent with Phase 7's "try simple first" over vector stores). If embedding-based semantic search is ever needed, `sqlite-vec` is the natural fit since SQLite is already the memory store — don't reach for a separate vector DB.

**Implementation — `backend/tools/document.py` (new file), `tools/__init__.py`, `agent.py`, `config.py`, `requirements.txt`:**
- `search_files(query, directory=None)` — `pathlib.rglob` + `re.search` (case-insensitive) over text files in the configured directory. Skips files > 1 MB; excludes `.venv`, `.git`, `node_modules`, `__pycache__`, `dist`, `build`. Returns up to 10 matching files, up to 3 snippets each (file path + line number + 120-char line). `directory` defaults to `get_settings().file_search_root`.
- `read_document(path)` — reads any file, extracting text via `pypdf` (pure Python, Apache 2.0) when the extension is `.pdf` (pages joined with `\n\n`), plain `read_text` otherwise. Truncates at 8000 chars (`_MAX_READ_CHARS`, same as `read_file`).
- `file_search_root: str = str(Path.home())` added to `config.py` — overridable via `FILE_SEARCH_ROOT` in `.env`.
- `pypdf>=4.0.0` added to `requirements.txt`.
- Both registered in `tools/__init__.py` TOOLS dict and added as schemas in `agent.py`'s `_TOOLS` array (after `read_page`). Not in `_APPROVAL_REQUIRED` — read-only, same risk tier as `read_file`/`list_dir`.

**No new test file** — per Phase 14's convention, `tools/` filesystem implementations are out of automated pytest scope. Direct verification via throwaway script confirmed: `search_files("asyncio", backend_dir)` returned 10 files with correct line snippets; `read_document("requirements.txt")` returned full file content. 39/39 existing tests still pass.

---

## Phase 24 — Browser Automation (Playwright)

**Problem solved:** Phase 17's `read_page` fetches and reads a page — read-only. No clicking, form-filling, logging in, or submitting. Phase 24 adds full browser interaction.

**Decision made (the open design question from the planned section):** credential handling — `browser_fill` takes whatever value the model is given, same as any other arg to `run_shell`. No special credential management. This is a single-user personal tool with local SQLite history; the user controls what they tell Jarvis to fill. The approval gate is the safety valve, same reasoning as `write_file`.

**Implementation — `backend/tools/browser_automation.py` (new), `tools/__init__.py`, `agent.py`, `requirements.txt`:**
- Three module-level globals: `_playwright_instance`, `_browser_instance`, `_page_instance` (all `None`). `_ensure_page()` lazily creates a browser session on first use — same teardownable-state pattern as `_SCREEN_WATCH`, not `@lru_cache`, because `browser_close()` needs to reset them.
- `browser_navigate(url)` — `page.goto(url, wait_until="domcontentloaded", timeout=15000)`.
- `browser_click(selector)` — `page.click(selector, timeout=5000)`.
- `browser_fill(selector, value)` — `page.fill(selector, value, timeout=5000)`.
- `browser_submit()` — `page.keyboard.press("Enter")`.
- `browser_get_text()` — `page.inner_text("body")`, truncated at 8000 chars.
- `browser_close()` — closes browser, stops playwright, sets all 3 globals to `None`.
- All sync implementations wrapped in `asyncio.to_thread` (same pattern as every other tool).
- `headless=False` — visible browser, appropriate for a personal desktop tool.
- `_APPROVAL_REQUIRED` expanded with 5 names: `browser_navigate`, `browser_click`, `browser_fill`, `browser_submit`, `browser_get_text`. `browser_close` is not gated — safe cleanup, same reasoning as `clear_screen_watch`.
- `_describe_action` has 5 new cases; `browser_fill` shows the selector, not the value (avoids surfacing passwords in the approval prompt).
- `playwright>=1.40.0` added to `requirements.txt`. One-time post-install step: `.venv\Scripts\playwright install chromium` (downloads Chromium binaries, ~150 MB — same convention as `piper.download_voices`/`ollama pull`).

**Test:** 1 new test in `test_agent_approval.py` — `test_browser_navigate_requires_approval`. 40/40 tests pass.

**Verified directly:** `browser_navigate("https://example.com")` opened a visible Chromium window, `browser_get_text()` returned the page text ("Example Domain..."), `browser_close()` closed the session. No llava or model dependency — these tools use the default text model only in the approval flow.

---

## Phase 25 (planned, not yet started)

**JARVIS Holographic Avatar — Visual Upgrade.**

The current UI has the right color palette (cyan HUD theme from Phase 12) but is still fundamentally a chat bubble interface. Phase 25 adds a canvas-based JARVIS hologram that animates in real time: rotating concentric rings, a glowing core orb, and — the key piece — a radial frequency waveform that pulses outward in sync with JARVIS's voice via the Web Audio API. The page layout shifts to two columns: the orb + HUD readouts on the left, chat messages on the right, like Tony Stark's workshop with a projection to the side while he works.

Visual reference: Iron Man 2 (Perception studio design) — cyan rotating arc-reactor rings, radial audio bars radiating outward from center when JARVIS speaks, a glowing core that breathes with state changes. Not a 3D render — pure canvas 2D with the right colors and motion reads as holographic.

---

### Design decisions (made in advance, don't re-litigate)

**No new npm packages.** Canvas API + Web Audio API are both built-in to the browser. No Three.js, no particle libraries, no audio libraries. This is a personal tool that already has a large dependency footprint from ML/Playwright; adding a rendering engine for one animation is not proportionate.

**Canvas, not CSS/SVG.** The waveform needs per-frame audio data from `AnalyserNode`. Canvas `requestAnimationFrame` is the right tool; SVG/CSS can't drive this without contortions.

**Two-column layout, not a stacked orb above chat.** An orb above the messages would eat ~200px of vertical space on every message view. Side-by-side gives the orb permanent real estate without hurting the chat panel. On screens < 640px the left column collapses to a slim strip (orb hidden, just status dot).

**`orbState` is derived, not separate state.** It's computed from existing state — `loading`, `orbAnalyser`, `recording`, `voiceState` — so it can't get out of sync. No extra `setState` calls.

**Web Audio per-playback AudioContext.** A new `AudioContext` is created each time `handleSpeak` is called and closed in `audio.onended`. This avoids the 6-context browser limit (each one lives only as long as the playback) and doesn't require a persistent context ref.

**HUD status readouts are static flavor text.** "SYSTEM · ONLINE", "NEURAL LINK · ACTIVE" etc. are decorative — they don't reflect real metrics. Only the bottom readout changes with `orbState`. This is appropriate: Iron Man's workshop panels have a lot of ambient information that's atmosphere, not data.

---

### Files changed

- `frontend/app/components/JarvisOrb.tsx` — new canvas component  
- `frontend/app/page.tsx` — layout restructure, `handleSpeak` upgrade, `orbAnalyser` state, derived `orbState`  
- `frontend/app/globals.css` — two new `@keyframes` for the canvas-less orb-container glow  

No backend changes. No new dependencies.

---

### `frontend/app/components/JarvisOrb.tsx` (new)

```tsx
"use client";
import { useEffect, useRef } from "react";

type OrbState = "idle" | "thinking" | "speaking" | "listening";

interface Props {
  state: OrbState;
  analyser: AnalyserNode | null;
  size?: number;
}

// Five concentric rings. [radius, angularSpeed (rad/frame), dashOn, dashOff, opacity]
// Negative speed = counter-clockwise.
const RINGS: [number, number, number, number, number][] = [
  [42,  0.005,  10,  6,  0.95],
  [60, -0.003,  14, 10,  0.75],
  [80,  0.002,   0,  0,  0.50],  // solid — used for spinning arc in "thinking"
  [102,-0.0013, 22, 14,  0.40],
  [122, 0.0007,  5, 38,  0.30],  // sparse dashes — outer accent ring
];

// 20 ambient particles (radius from center, start angle, angular speed, dot size, opacity)
// Pre-computed so they don't shift on each render; generated from a fixed seed.
const PARTICLES = Array.from({ length: 20 }, (_, i) => ({
  r:     88 + ((i * 17) % 40),           // 88–127 px from center
  angle: (i * 137.508 * Math.PI) / 180,  // golden-angle spread
  speed: ((i % 2 === 0 ? 1 : -1) * (0.0002 + (i % 5) * 0.00008)),
  size:  1 + (i % 3) * 0.5,
  alpha: 0.25 + (i % 4) * 0.1,
}));

export default function JarvisOrb({ state, analyser, size = 200 }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const rafRef    = useRef<number>(0);
  const tRef      = useRef(0);
  const particleAngles = useRef(PARTICLES.map(p => p.angle));

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    // High-DPI support
    const dpr = window.devicePixelRatio || 1;
    canvas.width  = size * dpr;
    canvas.height = size * dpr;
    canvas.style.width  = `${size}px`;
    canvas.style.height = `${size}px`;

    const ctx = canvas.getContext("2d")!;
    ctx.scale(dpr, dpr);

    const cx = size / 2;
    const cy = size / 2;
    const ringAngles = RINGS.map(() => 0);   // each ring's current rotation angle

    // Speed multiplier per state
    const speedMult: Record<OrbState, number> = {
      idle:      1,
      thinking:  3,
      speaking:  0.6,
      listening: 1.8,
    };

    function draw() {
      tRef.current += 1;
      const t = tRef.current;
      const mult = speedMult[state];

      ctx.clearRect(0, 0, size, size);

      // --- ambient particles ---
      PARTICLES.forEach((p, i) => {
        particleAngles.current[i] += p.speed * mult;
        const px = cx + p.r * Math.cos(particleAngles.current[i]);
        const py = cy + p.r * Math.sin(particleAngles.current[i]);
        ctx.beginPath();
        ctx.arc(px, py, p.size, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(0,200,255,${p.alpha})`;
        ctx.fill();
      });

      // --- rotating rings ---
      RINGS.forEach(([r, speed, dashOn, dashOff, opacity], idx) => {
        ringAngles[idx] += speed * mult;

        ctx.save();
        ctx.translate(cx, cy);
        ctx.rotate(ringAngles[idx]);
        ctx.strokeStyle = `rgba(0,210,255,${opacity})`;
        ctx.lineWidth = 1;

        if (state === "thinking" && idx === 2) {
          // Ring C (solid) becomes three chasing arcs in thinking state
          for (let k = 0; k < 3; k++) {
            ctx.beginPath();
            const start = (k * (2 * Math.PI / 3));
            ctx.arc(0, 0, r, start, start + 0.5);
            ctx.strokeStyle = `rgba(0,220,255,0.9)`;
            ctx.lineWidth = 2;
            ctx.stroke();
          }
        } else if (dashOn > 0) {
          ctx.setLineDash([dashOn, dashOff]);
          ctx.beginPath();
          ctx.arc(0, 0, r, 0, Math.PI * 2);
          ctx.stroke();
          ctx.setLineDash([]);
        } else {
          ctx.beginPath();
          ctx.arc(0, 0, r, 0, Math.PI * 2);
          ctx.stroke();
        }

        ctx.restore();

        // Four compass tick marks on ring D (idx 3)
        if (idx === 3) {
          for (let k = 0; k < 4; k++) {
            const angle = ringAngles[idx] + (k * Math.PI / 2);
            const inner = r - 6;
            const outer = r + 6;
            ctx.beginPath();
            ctx.moveTo(cx + inner * Math.cos(angle), cy + inner * Math.sin(angle));
            ctx.lineTo(cx + outer * Math.cos(angle), cy + outer * Math.sin(angle));
            ctx.strokeStyle = "rgba(0,220,255,0.7)";
            ctx.lineWidth = 1.5;
            ctx.stroke();
          }
        }
      });

      // --- frequency / time-domain bars ---
      if (analyser && (state === "speaking" || state === "listening")) {
        const N = analyser.frequencyBinCount;  // fftSize / 2
        const data = new Uint8Array(N);

        if (state === "speaking") {
          analyser.getByteFrequencyData(data);
          const BARS = Math.min(128, N);
          const BASE_R = RINGS[1][0];  // start at ring B radius
          for (let i = 0; i < BARS; i++) {
            const amp   = data[Math.floor(i * N / BARS)] / 255;
            const angle = (i / BARS) * Math.PI * 2 - Math.PI / 2;
            const barLen = amp * 55;
            const bright = Math.round(50 + amp * 50);
            ctx.beginPath();
            ctx.moveTo(
              cx + BASE_R * Math.cos(angle),
              cy + BASE_R * Math.sin(angle)
            );
            ctx.lineTo(
              cx + (BASE_R + barLen) * Math.cos(angle),
              cy + (BASE_R + barLen) * Math.sin(angle)
            );
            ctx.strokeStyle = `hsl(185,100%,${bright}%)`;
            ctx.lineWidth = 1.5;
            ctx.stroke();
          }
        } else {
          // listening: circular oscilloscope (time-domain waveform on ring A)
          analyser.getByteTimeDomainData(data);
          const BASE_R = RINGS[0][0];
          ctx.beginPath();
          for (let i = 0; i < N; i++) {
            const amp   = (data[i] - 128) / 128;
            const angle = (i / N) * Math.PI * 2 - Math.PI / 2;
            const r     = BASE_R + amp * 20;
            const x     = cx + r * Math.cos(angle);
            const y     = cy + r * Math.sin(angle);
            i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
          }
          ctx.closePath();
          ctx.strokeStyle = "rgba(255,180,0,0.85)";
          ctx.lineWidth = 1.5;
          ctx.stroke();
        }
      }

      // --- core orb ---
      const pulse = state === "thinking"
        ? 1 + 0.18 * Math.sin(t * 0.12)
        : state === "speaking"
        ? 1 + 0.08 * Math.sin(t * 0.04)
        : 1 + 0.06 * Math.sin(t * 0.018);  // idle breathe

      const coreR = 18 * pulse;
      const grad  = ctx.createRadialGradient(cx, cy, 0, cx, cy, coreR * 3);
      grad.addColorStop(0,   `rgba(180,240,255,${state === "speaking" ? 0.95 : 0.85})`);
      grad.addColorStop(0.3, `rgba(0,200,255,0.55)`);
      grad.addColorStop(0.7, `rgba(0,180,255,0.15)`);
      grad.addColorStop(1,   "transparent");
      ctx.beginPath();
      ctx.arc(cx, cy, coreR * 3, 0, Math.PI * 2);
      ctx.fillStyle = grad;
      ctx.fill();

      // crosshair at center
      const CH = 6;
      ctx.strokeStyle = "rgba(0,220,255,0.7)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(cx - CH, cy); ctx.lineTo(cx + CH, cy);
      ctx.moveTo(cx, cy - CH); ctx.lineTo(cx, cy + CH);
      ctx.stroke();

      rafRef.current = requestAnimationFrame(draw);
    }

    rafRef.current = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(rafRef.current);
  // Re-run the effect when state or analyser changes so `draw` closes over the latest values.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state, analyser, size]);

  return (
    <canvas
      ref={canvasRef}
      style={{ imageRendering: "pixelated" }}
      className="block"
    />
  );
}
```

---

### `frontend/app/page.tsx` changes

**1. Import JarvisOrb:**
```tsx
import JarvisOrb from "@/app/components/JarvisOrb";
```

**2. Add `orbAnalyser` state** (after `voiceState`):
```tsx
const [orbAnalyser, setOrbAnalyser] = useState<AnalyserNode | null>(null);
```

**3. Derive `orbState`** (as a const, not state — put it just before the `return`):
```tsx
const orbState: "idle" | "thinking" | "speaking" | "listening" =
  loading           ? "thinking"
  : orbAnalyser !== null ? "speaking"
  : (recording || voiceState === "awake") ? "listening"
  : "idle";
```

**4. Replace `handleSpeak`** — wire Web Audio API:
```tsx
async function handleSpeak(text: string) {
  if (!token) return;
  try {
    const blob = await synthesizeSpeech(text, token);
    const url  = URL.createObjectURL(blob);
    const audio = new Audio(url);

    // Web Audio pipeline: HTMLAudioElement → analyser → speakers
    const audioCtx = new AudioContext();
    await audioCtx.resume();   // needed if context starts suspended (Chrome autoplay policy)
    const source  = audioCtx.createMediaElementSource(audio);
    const analyser = audioCtx.createAnalyser();
    analyser.fftSize = 256;    // 128 frequency bins — enough for 128 radial bars
    source.connect(analyser);
    analyser.connect(audioCtx.destination);

    setOrbAnalyser(analyser);
    audio.onended = () => {
      URL.revokeObjectURL(url);
      setOrbAnalyser(null);
      audioCtx.close();
    };
    await audio.play();
  } catch {
    setMessages((prev) => [
      ...prev,
      { role: "jarvis", text: "Error generating speech.", time: Date.now() },
    ]);
  }
}
```

**5. Replace the entire JSX `return`** with the two-column layout:

The outer shell stays `flex flex-col h-full`. The new piece is between `<header>` and the voice console: a `flex-1 flex overflow-hidden` row containing the left orb panel and the right messages panel.

```tsx
return (
  <div className="flex flex-col h-full bg-gray-950 text-gray-100 font-hudmono">
    {/* Header */}
    <header className="hud-corner glow-border flex items-center justify-between px-4 py-3 bg-gray-900/60 border border-cyan-900/40 shrink-0">
      <span className="font-orbitron glow-text text-base tracking-widest text-cyan-400">JARVIS</span>
      <button
        onClick={() => { localStorage.removeItem("token"); router.replace("/login"); }}
        className="text-xs text-gray-500 hover:text-cyan-300 transition-colors cursor-pointer uppercase tracking-wide"
      >
        sign out
      </button>
    </header>

    {/* Main — two columns */}
    <div className="flex-1 flex overflow-hidden">

      {/* Left: orb + HUD readouts */}
      <div className="hidden sm:flex flex-col items-center justify-start pt-6 pb-4 px-3 w-[220px] shrink-0 border-r border-cyan-900/30 gap-4">
        <JarvisOrb state={orbState} analyser={orbAnalyser} size={180} />

        {/* Static HUD readouts */}
        <div className="w-full font-hudmono text-[10px] tracking-wide space-y-1.5 px-1">
          <HudRow label="SYSTEM"      value="ONLINE"   color="cyan"  />
          <HudRow label="NEURAL LINK" value="ACTIVE"   color="cyan"  />
          <HudRow label="NETWORK"     value="SECURE"   color="cyan"  />
          <HudRow label="AUDIO"       value="READY"    color="cyan"  />
          <div className="border-t border-cyan-900/40 pt-1.5">
            <HudRow
              label="STATUS"
              value={
                orbState === "thinking" ? "PROCESSING"
                : orbState === "speaking" ? "TRANSMITTING"
                : orbState === "listening" ? "LISTENING"
                : "NOMINAL"
              }
              color={orbState === "idle" ? "green" : "amber"}
            />
          </div>
        </div>
      </div>

      {/* Right: messages */}
      <div className="flex-1 overflow-y-auto px-4 py-4 space-y-3">
        {messages.length === 0 && (
          <p className="text-center text-gray-600 text-sm mt-20 uppercase tracking-wide">Awaiting input, sir.</p>
        )}
        {/* ...existing messages JSX unchanged... */}
        {/* ...existing loading dots JSX unchanged... */}
        {/* ...existing pendingApproval JSX unchanged... */}
        <div ref={bottomRef} />
      </div>

    </div>{/* end main row */}

    {/* Voice console — unchanged */}
    {/* Attached image preview — unchanged */}
    {/* Input form — unchanged */}
  </div>
);
```

**`HudRow`** — a small helper component, define it in the same file above `ChatPage`:
```tsx
function HudRow({ label, value, color }: { label: string; value: string; color: "cyan" | "amber" | "green" }) {
  const colorClass = color === "amber" ? "text-amber-400" : color === "green" ? "text-emerald-400" : "text-cyan-400";
  return (
    <div className="flex justify-between items-center">
      <span className="text-gray-500">{label}</span>
      <span className={`${colorClass} font-medium`}>{value}</span>
    </div>
  );
}
```

---

### `frontend/app/globals.css` additions

Add after the existing `.voice-dot-awake` rule:

```css
/* Phase 25 — orb container ambient glow pulse */
@keyframes orb-glow-idle {
  0%, 100% { box-shadow: 0 0 18px rgba(0, 210, 255, 0.08); }
  50%       { box-shadow: 0 0 32px rgba(0, 210, 255, 0.18); }
}

@keyframes orb-glow-active {
  0%, 100% { box-shadow: 0 0 24px rgba(0, 210, 255, 0.2); }
  50%       { box-shadow: 0 0 48px rgba(0, 210, 255, 0.45); }
}
```

These are applied inline via `className` on the `<JarvisOrb>`'s wrapper `<div>` in `page.tsx`:
```tsx
<div className={orbState === "idle" ? "orb-glow-idle" : "orb-glow-active"}>
  <JarvisOrb ... />
</div>
```

(Add `orb-glow-idle` and `orb-glow-active` as utility classes using those keyframes — or just use Tailwind's arbitrary `[animation:...]` syntax to keep it all in-file without CSS additions. Either approach works; CSS file is cleaner.)

---

### Verification

1. `npx tsc --noEmit` in `frontend/` — must pass with no errors.
2. `npm run dev` — chat page loads, two-column layout visible.
3. Idle state: rings rotate at different speeds and directions, particles drift between them, core breathes slowly.
4. Send a message: rings speed up (thinking), then return when reply arrives.
5. Click "play" on a Jarvis reply: radial bars pulse outward in sync with Kokoro TTS audio. Verify via browser DevTools audio graph (optional) or by ear.
6. Push-to-talk: circular oscilloscope waveform appears on ring A while recording.
7. On a narrow window (< 640px): left column hides cleanly, chat fills full width.
8. No memory leak: open DevTools Performance tab, trigger 5 TTS plays, confirm AudioContext count stays at ≤1 open at a time (each closes in `onended`).

---

### Commit

Single commit: `feat: Phase 25 — JARVIS holographic avatar (canvas orb, state-aware rings, audio waveform, two-column layout)`

---

## Phase 12 — UI Redesign + Tool-Use Transparency

Two independent pieces, built together: a visual theme overhaul of the login/chat screens, and showing which tools fired behind each reply.

**UI redesign:** moved off plain Tailwind gray/blue to a cyan "HUD" look across `frontend/app/login/page.tsx` and `frontend/app/page.tsx`.
- `layout.tsx` loads two Google fonts via `next/font/google` — `Orbitron` (display/headings) and `Share_Tech_Mono` (body) — as CSS variables (`--font-display`, `--font-hud-mono`), applied to `<html>`.
- `globals.css` maps those variables to Tailwind utility names (`font-orbitron`, `font-hudmono`) via a `@theme inline` block, adds a fixed scanline/vignette body background, `.glow-text`/`.glow-border` (cyan text-shadow/box-shadow accents), `.hud-corner` (a `clip-path` that notches two corners for a sci-fi panel silhouette), and two pulse `@keyframes` (`hud-pulse-slow`/`hud-pulse-fast`) used by the voice-state indicator dot and the loading "···" replacement (three staggered pulsing dots).
- `page.tsx`: the old text-label Mic/Always-Listen buttons became icon-only (`MicIcon`/`EarIcon`/`SendIcon`, small inline SVGs defined in the same file — no icon library added) with `title`/`aria-label` for accessibility, plus a colored status dot (`VOICE_DOT_CLASS`, keyed by `VoiceState`) replacing the old plain-text-only voice status line. Voice console (mic/ear buttons + status) was pulled out of the input form into its own row above it.
- Purely cosmetic — no auth, chat-routing, voice-pipeline, or approval-gating behavior changed. `npx tsc --noEmit` passes clean.

**Tool-use transparency:** each Jarvis reply bubble now shows a small timestamp and, when applicable, badges naming the tools that ran to produce it (e.g. "⚙ web_search").
- `backend/agent.py`: `_ChatState` and `ChatResult` both gained `tools_used: list[str] = field(default_factory=list)`. Appended to in `_process_tool_calls` and in `resolve_approval`'s approved branch — specifically only when `_run_tool` actually executes (not when a call is merely queued behind a pending approval, and not on denial), so the badge reflects what really ran, not what was attempted.
- `backend/main.py`: `ChatResponse` gained `tools_used: list[str] = []`, populated by `_to_response` on both the approval and normal-reply branches.
- `frontend/lib/api.ts`: `ChatResponse` type gained `tools_used?: string[]` — no functional change, just typing the new field through.
- `frontend/app/page.tsx`: `Message` gained `time: number` (stamped with `Date.now()` at append time everywhere a message is pushed — user messages, normal replies, reminders, and the various error-fallback messages) and `tools?: string[]` (only ever set on the normal-reply path inside `handleChatResponse`, since that's the only place `tools_used` comes back from the backend with real data).
- **Verified live in a real browser** on the new machine post-transfer: login screen renders the cyan HUD theme (Orbitron font, glow, clipped-corner panel) correctly, the chat screen's icon-only mic/ear/send buttons render correctly, and a tool-triggering message produced a reply with a timestamp and a `⚙ web_search`-style badge underneath, as designed. The only friction during this test was the pre-existing Known Issue (`llama3.1:8b`'s unreliable tool-call judgment, documented above) — not a Phase 12 regression.

---

## Phase 13 — Always-On Background Service (Tray + Autostart)

**Problem solved:** Phase 9 (reminders) and Phase 10 (always-listening) only worked while the Electron window was open — closing it killed the backend process entirely, undermining the "proactive, runs in the background" point of both.

**Decision made (the open question this phase started with):** window-close now silently minimizes to tray, *except* the very first time ever, which shows a one-time native notification ("Jarvis is still running in the tray") so it doesn't feel like the app secretly failed to quit. Every close after that is silent. Autostart-on-login is unconditional, no settings toggle.

**Implementation, entirely in `desktop/main.js` + one `desktop/package.json` addition:**
- `mainWindow.on("close", (event) => { ... })` calls `event.preventDefault()` + `mainWindow.hide()` instead of letting the window actually close — this is what keeps the app alive. A module-level `isQuitting` flag (set only by the tray menu's "Quit Jarvis" item, right before `app.quit()`) is what lets a real quit bypass this interception: `app.quit()` fires every window's `close` event as part of normal teardown, so without checking the flag, the same handler would `preventDefault()` that too and the app would get stuck hidden in the tray forever.
- `createTray()` builds a `Tray` with a right-click context menu ("Open Jarvis" / "Quit Jarvis") and a left-click handler that restores the window — standard Windows tray-app convention.
- `showTrayNoticeOnce()` checks for an empty marker file at `path.join(app.getPath("userData"), "tray-notice-shown")` — if missing, shows the one-time `Notification` (Electron's **main-process** API, distinct from the browser `Notification` API Phase 9 already uses in `page.tsx`) and writes the marker. No persistence library added — matches the project's "simplest option" convention. A write failure is logged, not fatal, consistent with this file's existing fail-open style (e.g. `waitForBackend`'s caller).
- `app.setLoginItemSettings({ openAtLogin: true })` called once in `app.whenReady()`, unconditionally.
- `window-all-closed`'s existing teardown (kill `backendProcess`, close `staticServer`) is unchanged in body — it's just no longer reachable via the X button, only via the real-quit path (tray → "Quit Jarvis" → `isQuitting = true` → window allowed to close → triggers `window-all-closed`). Alt+F4 fires the same `close` event, so it's already covered with no special-casing.
- Tray/installer icon reuses the existing stock `frontend/app/favicon.ico` (confirmed via `git log --follow` to be the unmodified create-next-app default, added in scaffolding commit `89a93b2`, never custom-designed) — added as a new `extraResources` entry (for the dev/packaged tray icon) and `win.icon` (for the NSIS installer/exe icon) in `package.json`. Designing a real branded icon was explicitly out of scope for this phase.

**Verified live**, after stopping the leftover Phase-6-built packaged `Jarvis.exe` and the manually-started dev backend/frontend that were already running (to avoid port 8000/3000 conflicts — `desktop/main.js` spawns its own copies of both): launched via `npm start` in `desktop/`, confirmed no errors in the Electron log (Tray/Menu/Notification construction didn't throw), confirmed the registry `Run` key gained a new entry (dev-mode caveat: it points at the generic `electron.exe` binary rather than a real launch command, since there's no packaged exe to target yet — this resolves correctly once built into a real installer, where `process.execPath` is the actual `Jarvis.exe`). User then directly confirmed on-screen: tray icon appears, clicking the window's X hides it (doesn't quit) with the one-time notification firing, clicking the tray icon restores the window, and "Quit Jarvis" from the tray menu actually exits — confirmed via `tasklist` that both the Electron process and its spawned backend were fully gone afterward.

**Resolved after the initial test:** the window served during that test was the *static* `frontend/out` export, which predated Phase 12's HUD redesign (still showed the old plain-text theme) — fixed by running `npm run build` in `frontend/`, confirmed the new `out/` build's CSS now contains the HUD theme classes (`glow-text`, `hud-corner`). Didn't affect Phase 13's tray/close logic at all; just means the next installer package will reflect the current look.

---

## Phase 14 — Automated Test Suite

**Problem solved:** every phase before this (1 through 13) was verified with hand-written throwaway scripts that got deleted afterward. That proved the *initial* implementation worked, but nothing re-checked it — a future change to `agent.py`'s state machine or `memory.py`'s SQL could have silently broken Phase 3's approval gating or Phase 7's summarization with no warning.

**Decision made (the open question this phase started with):** local `pytest` only, no CI/GitHub Actions. Scope: backend-only, and within backend, the highest-value surfaces rather than exhaustive coverage — `memory.py` (every public function), `agent.py`'s tool-call/approval-gating state machine, `_maybe_summarize`'s cursor logic, and a few `main.py` endpoint smoke tests. Explicitly not covered: the 11 individual tools in `tools/` (network/filesystem/subprocess-heavy), `voice.py` (ML model loading), frontend.

**Implementation — `backend/tests/`:**
- `conftest.py` provides three pieces every other test file relies on:
  - `fake_acompletion` — monkeypatches `litellm.acompletion` (works because `agent.py` does `import litellm`, a module reference, not `from litellm import acompletion`) with a hand-rolled fake returning a queue of scripted responses. Uses plain dataclasses (`FakeFunction`/`FakeToolCall`/`FakeMessage`/`FakeChoice`/`FakeResponse`) shaped to exactly what `agent.py` reads (`response.choices[0].message.content`/`.tool_calls`, each tool call's `.id`/`.function.name`/`.function.arguments`) — not `unittest.mock.Mock`, so a wrongly-shaped fake fails loudly with `AttributeError` instead of `Mock` silently auto-creating any attribute.
  - `isolated_db` (autouse) — points a fresh `Settings(db_path=...)` at a `tmp_path` file and calls `memory.init_db()` against it. The real subtlety: `memory.py` and `agent.py` both do `from config import get_settings` (a name-rebind into their own module namespace), so patching `config.get_settings` alone does nothing for either — the fixture monkeypatches `get_settings` in `config`, `memory`, and `agent` separately. The real `backend/jarvis.db` is never opened by the suite under any circumstance — verified directly (see below).
  - `clear_pending` (autouse) — resets `agent._PENDING` (module-level mutable dict) before and after every test, since it's mutated by `_process_tool_calls`/`resolve_approval` and could otherwise leak state across tests.
- Five test files: `test_memory.py` (every public `memory.py` function — round-trips, upserts, session-scoping, the reminder due/redelivery guard), `test_agent_chat.py` (happy path, a non-gated tool round-trip, round-exhaustion fail-clean), `test_agent_approval.py` (pause+approve+resume, pause+deny, unknown-approval-id), `test_agent_summarize.py` (codifies the exact Phase 7 throwaway-script scenario permanently: doesn't trigger below threshold, triggers at threshold, doesn't double-summarize on a repeat call with no new aged-out messages), `test_main.py` (`/health` needs no auth, `/chat` rejects missing/invalid tokens, a valid token reaches `agent.chat` — with `agent.chat` itself monkeypatched so this test never touches the LLM).
- `pytest.ini`: `asyncio_mode = auto` (every test/fixture is async-first, so no `@pytest.mark.asyncio` needed anywhere) + `testpaths = tests`.
- `requirements.txt` gained a `# Phase 14` section: `pytest`, `pytest-asyncio`, `httpx` (the last already an installed transitive FastAPI dependency, but declared directly since `TestClient` needs it).

**Verified caveat, not a bug:** `test_main.py`'s auth tests work correctly, but not for the obvious reason — `auth.py`'s `get_current_user` dependency (`Depends(get_settings)`) captured the real, unpatched `config.get_settings` function object at module-import time, before `isolated_db` ever runs, so patching the `get_settings` name doesn't change what that already-bound dependency calls. Token creation (via the patched `get_settings()` in the test body) and the dependency's verification (via the real, unpatched one) still agree, because both ultimately load the same real `.env`'s `JWT_SECRET`/`JWT_ALGORITHM` — incidental, not designed. Flagged with a comment directly in `test_main.py` for future-you.

**Verified directly:**
1. `pytest` run from `backend/`: all 24 tests pass (first run ~38s — cold import of the heavy ML libs `voice.py` pulls in transitively; second run ~4s).
2. Ran twice in a row — identical 24/24 pass both times.
3. Checked `backend/jarvis.db`'s real row counts (facts/conversations/reminders) before and after running the suite — unchanged, confirming the real database is never touched.
4. Deliberately broke `_SUMMARIZE_TRIGGER` (10 → 999) to confirm the suite actually catches a real regression — the two summarization-threshold tests failed as expected with a clear assertion (`assert 0 == 1`, no completion call happened when one should have). Reverted immediately after confirming (`git diff` showed no residual change).

**How to run:** `cd backend && pytest` before committing any change to `agent.py`, `memory.py`, or `main.py` — no CI runs this automatically (explicit decision), so it's a manual pre-commit habit, not an enforced gate.

---

## Phase 16 — Vision / Multimodal Input

**Problem solved:** Jarvis was text/voice-only — no way to show it an image (a screenshot of an error, a photo, a document) and ask about it.

**Decision made (the open question this phase started with — model choice):** local Ollama vision model, `llava`, via a new `ollama_vision_model` setting in `config.py` — not routing to `claude`/`openai`, to stay consistent with the project's open-source-only preference. `agent._resolve_model(settings, has_image=...)` picks `ollama_vision_model` instead of the normal `ollama_model` whenever an image is in play, for either of the two pieces below.

**Built both staged pieces from the original plan, not just 16a:**
- **16a — image upload.** New `POST /chat/image` (multipart: `image` file + `message`/`session_id` form fields) in `main.py`, reading and base64-encoding the upload, then calling `agent.chat(message, session_id, image_b64=...)`. `agent.chat`'s `messages` list builds a multimodal user-content block (`{"type": "text", ...}` + `{"type": "image_url", ...}`) when an image is present.
- **16b — `screenshot` tool.** New `tools/computer.py` function using `mss` to grab the primary monitor (`sct.monitors[1]`, not `[0]` which is the "all monitors" bbox) and return base64 PNG. Approval-gated like Phase 3's other execute/mutate tools (`_APPROVAL_REQUIRED` in `agent.py` now includes `"screenshot"`) — reading the desktop is exactly the kind of potentially-sensitive action the Phase 3 approval-gating model exists for. `agent._append_tool_result` special-cases `name == "screenshot"`: instead of injecting the base64 string as literal tool-result text, it builds the same `image_url` content block 16a uses, and switches the in-flight `kwargs["model"]` to the vision model for that round.

**Real bug found and fixed during live testing (two-layer root cause):**
1. The first fix attempt — dropping the API-level `tools`/`tool_choice` kwargs entirely on image-attached turns — wasn't sufficient on its own. Live-tested against the real backend, the model kept emitting tool-call-shaped JSON as plain text (e.g. `{"type": "function", "function": {"name": "screenshot", ...}}`) instead of ever describing the image. Root cause: `_BASE_SYSTEM_PROMPT`'s plain-text tool-usage instructions ("Use screenshot to...", "call save_fact...") were still being sent every turn regardless of whether the `tools` API param was present, and that prose alone was enough to prime llava into echoing tool-call-shaped output. Fixed by splitting those instructions out into a new `_TOOL_INSTRUCTIONS` constant, only appended in `_build_system_prompt` when `include_tools=True` — `chat()` now passes `include_tools=image_b64 is None`. Same reasoning Phase 7's `_maybe_summarize` already applies to its own no-tools completion call, just not previously extended to the image path.
2. Even after that fix, a second, unrelated confound kept producing the same symptom: earlier broken test rounds (before fix #1 landed) had caused the model to hallucinate several `save_fact` calls with junk content (`greeting: hello`, `user_id: 123456`, `user_favorite_color: blue`, etc.) into the real `facts` table. Since facts are loaded into *every* system prompt regardless of session (`_build_system_prompt` → `memory.get_facts()`), this junk kept confusing the model on every subsequent test, including brand-new sessions, even after fix #1 was verified correct in isolation (confirmed by monkeypatching `memory.get_facts` to return `{}` in a standalone script — the model immediately gave a correct, in-character image description). Fixed by clearing the polluted facts directly in the database (a data cleanup, not a code change) — confirmed with the user first since it mutates persistent memory, who chose to wipe the table entirely rather than keep any of it.

**Verified live**, end to end, against the real running backend with `llava` on CPU (~2-4 min per round-trip, expected for CPU-only vision inference): with a clean session and clean facts, a `POST /chat/image` call returned an actual content-aware description of the attached image (a real screenshot of a terminal/code session) instead of a hallucinated tool call, with `tools_used: []` confirming no tool was invoked. Description *accuracy* itself is mediocre — llava misread some specifics (called it a Python/`requests` script with an email client visible, when it was actually a Claude Code terminal diff) — that's local-model vision quality, not a bug in the integration.

**Known related risk, not reproduced or fixed:** the screenshot path (16b) drops `tools` from the API call for the round that actually sees the captured image (same mechanism as 16a), but the system message already present in that conversation's history from round 1 — built when tools were legitimately available, since the model needs them to decide to call `screenshot` in the first place — still carries the full `_TOOL_INSTRUCTIONS` text verbatim. The same hallucination class from bug #1 above could theoretically resurface there, since dropping the kwarg doesn't retroactively edit history. Flagged for awareness; not exercised by the live test above (which only covered 16a).

**Tests:** `backend/tests/test_agent_chat.py` extended to assert `tools`/`tool_choice` are absent from the litellm call on image-attached turns. New `backend/tests/test_agent_screenshot.py` covers the screenshot flow: model switches to the vision model for the image round, `tools`/`tool_choice` dropped for that round, and a denial doesn't inject an image message. All 27 backend tests pass.

**New dependency:** `mss` (screenshot capture) and `Pillow` (litellm's Ollama image-conversion path needs it) added to `requirements.txt`.

---

## Phase 15 — Calendar Integration (Self-Hosted CalDAV)

**Problem solved:** Jarvis had agentic email but no calendar — no way to check upcoming events, schedule one, or cancel one.

**Decision made (redirected from original plan):** instead of Jarvis acting as a CalDAV *client* against an external account (Google/iCloud, same OAuth/app-password ceremony as Phase 2 but for calendar), Jarvis *hosts* its own calendar via **Radicale** — a mature, lightweight, Python-native, open-source CalDAV server (`pip install radicale`). This is consistent with the "fully open source, no accounts" preference even more strictly than the original draft. The calendar is a real CalDAV endpoint, subscribable from any local app (Windows Calendar, Thunderbird, Outlook) at `http://localhost:5232` with the `jarvis`/`CALENDAR_PASSWORD` credential — no external service, no OAuth.

**Auth:** Radicale's `htpasswd` auth type (HTTP Basic, the only thing CalDAV clients speak), single username `jarvis`. `CALENDAR_PASSWORD` in `.env` (same convention as `GMAIL_APP_PASSWORD`). `lifespan()` generates `backend/calendar_data/htpasswd` automatically via `passlib.apache.HtpasswdFile` if it doesn't exist — no manual setup step.

**Implementation:**
- `backend/radicale.conf` (checked in, not gitignored) — binds to `127.0.0.1:5232`, `multifilesystem` storage at `backend/calendar_data/collections/`, `htpasswd` auth pointing at `backend/calendar_data/htpasswd`. Absolute paths hardcoded (same single-machine convention as `config.py`/`voice.py`'s frozen-path fallbacks).
- `backend/tools/calendar.py` — `_get_calendar()` (`@lru_cache`, same pattern as `_whisper()`/`_piper()`) connects via `caldav.DAVClient`. `create_event` builds a VEVENT via `icalendar` and saves it; `list_events(days_ahead=7)` calls `date_search` and formats title/start/end/UID; `cancel_event(event_id)` calls `event_by_uid(uid).delete()`. All three have async wrappers via `asyncio.to_thread`.
- `backend/main.py` `lifespan()` — after `memory.init_db()`: generates htpasswd if missing, spawns `python -m radicale --config radicale.conf` (stored on `app.state.radicale`), polls `http://127.0.0.1:5232/` until a response (same "wait for readiness" pattern as `desktop/main.js waitForBackend`), then ensures the "Jarvis" calendar collection exists via `principal.make_calendar(name="Jarvis", cal_id="jarvis")` (idempotent). After `yield`, terminates the subprocess. Entire block skipped if `CALENDAR_PASSWORD` is empty — backend still starts fine without a calendar configured.
- `backend/tools/__init__.py` — `create_event`, `list_events`, `cancel_event` added to `TOOLS`.
- `backend/agent.py` — 3 new schemas in `_TOOLS`, one sentence added to `_TOOL_INSTRUCTIONS`. Not in `_APPROVAL_REQUIRED` (personal scheduling data, same tier as Phase 9's reminder tools).
- `backend/requirements.txt` — `radicale>=3.3.0`, `caldav>=1.3.0`, `icalendar>=6.0.0`.
- `backend/calendar_data/` added to `.gitignore` (storage + generated htpasswd).

**Subscribe URL for local calendar apps:** `http://localhost:5232/jarvis/jarvis/` — username `jarvis`, password = whatever you set in `CALENDAR_PASSWORD`.

**No new test file** — subprocess/network integrations are explicitly out of automated pytest scope (same decision as Phase 14 made for `web_search`, email tools, and Phase 17's `read_page`). All existing backend tests unaffected.

**Verification results:**
1. Backend starts cleanly — Radicale subprocess starts, `calendar_data/htpasswd` auto-generated (`jarvis:$apr1$...` MD5-APR1 format), "Jarvis" collection created, backend health confirmed. **One real gotcha discovered**: `radicale.conf` was initially written with `htpasswd_encryption = bcrypt`, but `passlib.apache.HtpasswdFile` generates MD5-APR1 (`$apr1$`) hashes by default, not bcrypt — so Radicale's bcrypt verifier rejected the MD5 hash with a 401. Fixed by changing `radicale.conf` to `htpasswd_encryption = md5`. Also: `Stop-Process -Force` on Windows kills uvicorn but not its spawned Radicale subprocess — the orphaned process held port 5232 with the old config until all Python processes were killed. Both issues are resolved; `radicale.conf` (checked in) now correctly specifies `md5`.
2. Direct tool round-trip verified: `create_event("Phase 15 smoke test", ...)` returned a UID, `list_events(7)` listed it with correct title/time, `cancel_event(uid)` deleted it, `list_events(7)` returned "No upcoming events." — confirmed.
3. Wrong-password request to `http://127.0.0.1:5232/jarvis/` returned HTTP 401 — confirmed.
4. Live end-to-end through chat: skipped — direct test above is the real correctness bar, and the Known Issue (`llama3.1:8b` unreliable tool calling) would obscure results anyway.
5. Subscribe from a local calendar app: not tested — steps 2–3 confirm the CalDAV server and tools work correctly; subscription URL is `http://localhost:5232/jarvis/jarvis/`, username `jarvis`, password = `CALENDAR_PASSWORD` from `.env`.

---

## Phase 17 — Browser-Level Tool (Fetch + Read a Specific Page)

**Problem solved:** Phase 1d's `web_search` only returns search-result snippets (via `ddgs`) — no way for Jarvis to open a specific URL and read the actual page content.

**Decision made (the open question this phase started with — risk tier):** ungated, like `web_search`/`list_inbox` — read-only, no more capable than `web_search` already is, just deeper into one page. Confirmed explicitly with the user before building, since it's a genuinely new agent-initiated network surface (model picks the URL).

**Implementation:** new `backend/tools/browser.py`, `read_page(url)` — `requests.get` (10s timeout, explicit `User-Agent` header since some sites block the default `python-requests` UA) + `BeautifulSoup` to strip `<script>`/`<style>` and extract readable text, truncated at 8000 chars (same convention as `computer.py`'s `read_file`). Registered in `tools/__init__.py`'s `TOOLS` dict and `agent.py`'s `_TOOLS`/`_TOOL_INSTRUCTIONS`, **not** added to `_APPROVAL_REQUIRED` per the ungated decision. `requests` + `beautifulsoup4` added to `requirements.txt`.

**Safety addition beyond the original draft plan:** since this tool is ungated (no human-in-the-loop check at all) and the URL is model-chosen, `_is_safe_url` in `browser.py` requires `http`/`https` and resolves the hostname via `socket.gethostbyname`, refusing loopback/private/link-local targets (e.g. `localhost`, `127.0.0.1`) before ever fetching. This is a boundary check on a new external input source — the same category as the project's existing input validation, just applied to a network target instead of a file path or shell string — not speculative hardening.

**Tests:** per the established Phase 14 convention, network-touching tools (`web_search`, the email tools, and now this one) are explicitly out of scope for the automated pytest suite — `web_search` itself has no dedicated test, and the agent-level tool-dispatch mechanism is already covered generically. No new test file added; all 27 existing backend tests still pass.

**Verified directly** (bypassing the LLM, the project's standard "direct tool testing" convention): a real call to `read_page("https://example.com")` returned the actual page text; `read_page("http://localhost:8000/health")` was correctly refused by `_is_safe_url` rather than fetched.

**Live end-to-end through chat reproduced the pre-existing Known Issue instead of confirming reliable tool selection.** Asked Jarvis twice to read `https://example.com` — once plainly, once explicitly naming `read_page` — and both times the model called `web_search` three times instead, exhausted the round budget, and fell through to the standard clean-failure message. This is the same `llama3.1:8b` tool-call-judgment unreliability documented in the Known Issue section above (now choosing among more tools than ever), not a defect introduced by this phase — the tool itself is confirmed working via the direct test above. Re-verify this specific case if a stronger model is ever swapped in.

---

## Bugs Fixed This Session (context for "why does the code look like this")

1. **`CORS_ORIGINS` needed JSON-list format.** `cors_origins: list[str]` in `config.py` is parsed by pydantic-settings as JSON from the env var — a bare `http://localhost:3000` crashes on startup. Must be `["http://localhost:3000"]`.
2. **`duckduckgo_search` → `ddgs`.** The package was renamed upstream with a breaking API change (`AsyncDDGS` removed). `search.py` now uses `ddgs.DDGS().text()` wrapped in `asyncio.to_thread` (it's sync, not async).
3. **Agent loop could return an empty reply.** If the model exhausted all 3 tool-call rounds without producing text, `agent.py` returned `""`. Fixed to return a fixed clean-failure message instead of an empty string. (An earlier attempt forced one more completion with `tools` dropped — this sometimes caused the model to hallucinate entirely fabricated conversation turns from the tool-call-laden history, so that approach was reverted in favor of just failing clean.)
4. **`.env` was never actually being read.** `config.py` had `env_file=".env"`, resolved relative to the *current working directory*. Since uvicorn is run from `backend/` but `.env` lives in the project root, this never matched — `Settings()` silently used class defaults the entire time. Masked because every default happened to coincide with the `.env` value (admin/changeme, and `ollama_model`'s class default `"llama3.1"` mapping to the same Ollama tag as `llama3.1:8b`). Surfaced when `gmail_email`/`gmail_app_password` had no such default. Fixed by resolving the path from `__file__` instead of cwd.
5. **Tool exceptions crashed the whole request.** A malformed tool argument (e.g. model passing a garbage string to `read_email`) raised uncaught, 502ing the entire `/chat` call. `_run_tool` now catches exceptions and returns them as a tool-result string so the loop can continue or fail clean gracefully.
6. **Frontend 404 on `/login`** turned out to be a stale Turbopack `.next` cache, not a code bug — `rm -rf .next` and restart fixed it.

---

## What's Next

- **Phases 6, 7, 9, 10, 12, 13, 14, 16, 17, 18, 19, 20, 21, 22, 23, and 24 are done; Phase 8 is deferred** — see their dedicated sections above.
- **Run `cd backend && pytest` before committing any change to `agent.py`, `memory.py`, or `main.py`** — 40/40 tests cover the tool-call/approval state machine and memory persistence; not wired into CI, so this is a manual habit.
- **`ollama pull llava` to enable vision features** — Phase 16's `screenshot` tool and Phase 22's `watch_screen` both need the `llava` model. Neither is currently installed (only `llama3.1:8b` and `qwen2.5:14b` are pulled). This is a pre-existing gap, not a new bug.
- **Phase 24 (browser automation) is done** — `browser_navigate`, `browser_click`, `browser_fill`, `browser_submit`, `browser_get_text`, `browser_close` verified directly; 40/40 tests pass. `playwright install chromium` required as a one-time setup step if not already done.
- **Phase 11 (custom "Jarvis"-only wake word)** — not started, needs training a model from scratch (synthetic speech generation + classifier training). See its section above.
- **Phase 5 (remote access)**: paused, not abandoned. Before resuming, needs an explicit decision with the user on Tailscale vs. a tunnel service — see Phase 5 section above.
- **Phase 2 continuation**: ProtonMail, once Bridge is set up on a paid plan.
- Revisit the Known Issue above once a stronger model is in place — with now 20+ tools registered, `llama3.1:8b`'s tool-call judgment is increasingly unreliable.
- **Phase 16's known related risk (screenshot path system-prompt priming) is flagged, not reproduced** — see its section above. If the screenshot tool is ever seen hallucinating a tool call instead of describing the captured desktop, this is the first thing to check.
- **Phase 13's frontend is stale** — the packaged static export still predates Phase 12's HUD redesign. Run `npm run build` in `frontend/` before the next `npm run dist` in `desktop/`.
- **Phase 21 PyInstaller note**: next Phase 6 rebuild needs `--collect-all kokoro_onnx --collect-all espeakng_loader --collect-all phonemizer` added to the pyinstaller command.
