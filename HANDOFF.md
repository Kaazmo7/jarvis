# Jarvis â€” Handoff Doc

Read this to get fully up to speed before doing anything else.

---

## What Jarvis Is

A personal AI agent â€” not a chatbot. It takes real actions (web search, memory, email, eventually computer control), remembers the user across sessions, and will eventually be accessible from any device. Inspired by Iron Man's Jarvis/Friday.

**Repo:** https://github.com/Kaazmo7/jarvis (private)
**Local path:** `C:\Users\dudle\Projects\jarvis`
**Platform:** Windows (native, not WSL) â€” Python 3.12, Node.js, Ollama all installed natively.

---

## Current Status

Phase 1 is fully built and verified end-to-end on Windows. Phase 2 (email) has Gmail working end-to-end, including a real test send to two external recipients. ProtonMail is not implemented (no Bridge available â€” see below). Phase 3 (computer control) is built and verified end-to-end against the real running backend, including the approval-gating flow, with a real browser click-through completed. Phase 4 (voice) is built and verified end-to-end in the real browser too. Phase 5 (remote access) shipped as Milestone C â€” a public Cloudflare Tunnel at jarvis.m4tthew.org, see that section and REMOTE_SETUP.md. Phase 6 (desktop app) is built and verified end-to-end â€” a real Windows installer that produces a working Start Menu app, not just a dev-mode build. Phase 7 (memory summarization + personality) is built and verified. Phase 8 (PWA wrapper) shipped with Milestone C â€” installable on the phone. Phase 9 (proactive reminders) is built, with the storage/delivery mechanism verified directly against the running backend â€” see its section below for a caveat on browser-level notification verification. Phase 10 (always-listening voice) is built, with the wake-word model and WebSocket state machine verified directly against the running backend â€” see its section below for the same kind of live-browser-mic caveat. Phase 12 (HUD-theme UI redesign + per-message tool-use transparency) is built and verified live in a real browser â€” see its section below. Phase 13 (always-on tray + autostart) is built and verified live end-to-end â€” see its section below. Phase 14 (automated backend test suite) is built and verified â€” 24/24 tests pass, see its section below. Phase 16 (vision/multimodal input â€” image upload + screenshot tool) is built and verified live against the real running backend, see its section below. Phase 17 (browser-level read_page tool) is built and verified directly (bypassing the LLM); the live end-to-end chat test hit the pre-existing Known Issue instead of confirming the tool gets reliably chosen â€” see its section below. Phase 15 (calendar integration â€” self-hosted Radicale CalDAV) is built and verified end-to-end â€” see its section below. Phase 18 (task/todo management), Phase 19 (notes), Phase 20 (contacts), Phase 21 (Kokoro TTS), Phase 22 (screen monitoring), Phase 23 (local file search), Phase 24 (browser automation), and Phase 25 (JARVIS holographic avatar) are all done â€” see their sections below.

| Phase | What | Status |
|---|---|---|
| 1a | Repo + structure + config + JWT auth | Done |
| 1b | `/chat` endpoint â€” LiteLLM multi-provider | Done |
| 1c | SQLite memory â€” facts + conversation history | Done, verified end-to-end |
| 1d | Web search â€” DuckDuckGo (no API key needed) | Done, verified end-to-end |
| 1e | Next.js chat UI â€” login + chat interface | Done |
| 2 | Email â€” Gmail done and verified (real send tested); ProtonMail pending Bridge | In progress |
| 3 | Computer control â€” run_code/run_shell/read_file/write_file/list_dir/open_app, with approval gating on risky ones | Done, verified end-to-end incl. real browser click-through |
| 4 | Voice â€” local Whisper STT + local Piper TTS, push-to-talk | Done, verified end-to-end incl. real browser click-through |
| 5 | Remote access | Done (Milestone C) â€” Cloudflare Tunnel at jarvis.m4tthew.org, see `REMOTE_SETUP.md` |
| 6 | Desktop app â€” Electron + PyInstaller, real Windows installer | Done, verified end-to-end incl. installing and launching the real built installer |
| 7 | Memory summarization, memory.md export, JARVIS personality | Done, verified end-to-end |
| 8 | PWA wrapper | Done (via Milestone C) â€” manifest + icons + service worker, installable on phone |
| 9 | Proactive reminders/scheduling | Done â€” storage/delivery verified directly; browser notification not visually confirmed, see below |
| 10 | Always-listening voice â€” `hey_jarvis` wake word, openwakeword | Done â€” wake-word model and WebSocket pipeline verified directly; live mic test not done, see below |
| 11 | Custom "Jarvis"-only wake word (no "hey") | Not started â€” needs training a model from scratch |
| 12 | UI redesign (HUD/sci-fi theme) + per-message tool-use transparency | Done, verified live in browser |
| 13 | Always-on background service â€” system tray + autostart | Done, verified live end-to-end |
| 14 | Automated test suite (backend, pytest) | Done â€” 24/24 tests pass |
| 15 | Calendar integration (CalDAV) â€” self-hosted Radicale, subscribable by local apps | Done, verified end-to-end |
| 16 | Vision/multimodal input â€” image upload + screenshot tool | Done, verified live against the real backend |
| 17 | Browser-level tool â€” fetch + read a specific page | Done, tool verified directly; live chat test hit the Known Issue instead, see below |
| 18 | Task/todo management â€” create_task, list_tasks, complete_task | Done â€” 39 tests pass |
| 19 | Notes system â€” create_note, list_notes, read_note, delete_note | Done â€” 39 tests pass |
| 20 | Contacts â€” create_contact, list_contacts, get_contact, update_contact, delete_contact | Done â€” 39 tests pass |
| 21 | Better voice â€” Kokoro TTS (bm_george), Piper fallback | Done â€” verified directly, 39 tests pass |
| 22 | Screen monitoring â€” watch_screen/clear_screen_watch, background asyncio loop | Done â€” state machine and tests verified; live vision blocked by missing llava model |
| 23 | Local file search / document Q&A â€” search_files, read_document | Done â€” verified directly; 39 tests pass |
| 24 | Browser automation â€” browser_navigate/click/fill/submit/get_text/close, Playwright, all approval-gated except browser_close | Done â€” verified directly; 40 tests pass |
| 25 | JARVIS holographic avatar â€” canvas orb, state-aware rings/waveform, Web Audio API sync, two-column HUD layout | Done â€” tsc clean, dev server confirmed |
| 41 | Settings tab + first-run onboarding wizard — /setup API, in-app config editing, one-click installers, in-app Spotify OAuth | Done — verified live end-to-end incl. a real password rotation and a real 310MB model download |

**Both backend and frontend were left running at the end of the last session** (`localhost:8000` / `localhost:3000`) â€” check before starting new instances, you may get a port conflict.

---

## Known Issue â€” read this before debugging "broken" chat

**Update (2026-07-07): the model was swapped to `qwen3:8b`** (`OLLAMA_MODEL` in `.env`). To make it work, `_resolve_model` in `agent.py` now routes Ollama through litellm's `ollama_chat/` prefix (native `/api/chat`) — the legacy `ollama/` generate path hangs on thinking models like qwen3 when tools are attached — and every Ollama completion call passes `think=False` (thinking tokens multiply CPU latency ~6x per round on CPU; Ollama silently ignores the flag for non-thinking models like llama3.1, so switching back is safe). Whether qwen3:8b meaningfully improves the tool-call judgment issue below hasn't been assessed yet — the paragraphs below describe llama3.1:8b behavior.

**The previous model (`llama3.1:8b` via Ollama) frequently calls a tool when it shouldn't, instead of just answering.** With 7 tools registered (web_search, save_fact, forget_fact, list_inbox, read_email, draft_email, send_email), even a plain "hello" can make it call `save_fact` or `web_search` for no reason, loop through all 3 tool-call rounds without ever producing text, and fall through to a hardcoded clean-failure message: *"I wasn't able to complete that â€” could you try rephrasing?"*

This was diagnosed thoroughly this session:
- It is **not** a bug in `web_search`, `memory.py`, or the email tools â€” all four were tested directly (bypassing the LLM) and work correctly.
- It is **not** the agent loop logic â€” that was hardened (see below) and is working as designed.
- A system-prompt instruction telling the model not to call tools unnecessarily was tried and **did not fix it**.
- It **is** `llama3.1:8b`'s tool-call judgment being unreliable once there are this many tools to choose from. Smaller/quantized local models are known to struggle here.

**Decision (accepted, don't re-litigate without new information): live with it for now.** The user plans to swap to a stronger model eventually (`LLM_PROVIDER`/`OLLAMA_MODEL` in `.env`, or switch to `claude`/`openai` â€” zero code changes needed either way). Don't sink more effort into prompting this specific model unless asked. If chat seems flaky, this is why â€” verify the underlying tool/feature directly (see "Direct tool testing" below) before assuming something is broken.

---

## Get It Running

### Prerequisites on Windows
- Python 3.12+, Node.js, Ollama all installed and on PATH (Ollama: `C:\Users\dudle\AppData\Local\Programs\Ollama\ollama.exe` if not on PATH)
- Ollama model pulled: `ollama pull llama3.1:8b` (not `llama3.2:1b` â€” see Key Decisions)
- `.env` already exists at the **project root** (`C:\Users\dudle\Projects\jarvis\.env`, gitignored) with real values filled in, including `GMAIL_EMAIL`/`GMAIL_APP_PASSWORD`. If it's missing, copy `.env.sample` and fill in â€” note `CORS_ORIGINS` must be JSON-list format (`["http://localhost:3000"]`), not a bare string, or the backend crashes on startup.

### 1. Backend

```powershell
cd C:\Users\dudle\Projects\jarvis\backend
.venv\Scripts\activate   # venv already exists; if not: python -m venv .venv && pip install -r requirements.txt
uvicorn main:app --reload
```

Backend runs at `http://localhost:8000`. Docs at `http://localhost:8000/docs`.

**Important:** run uvicorn from `backend/` as shown above â€” `config.py` resolves `.env` relative to its own file location (project root), not cwd, so this works regardless of where you launch it from. (This was a real bug earlier â€” see Bugs Fixed.)

### 2. Frontend

```powershell
cd C:\Users\dudle\Projects\jarvis\frontend
npm run dev   # node_modules and .env.local already exist; if not: npm install && cp env.local.sample .env.local
```

Frontend runs at `http://localhost:3000`. If you get a 404 on `/login` (or any route) that shouldn't be 404ing, it's a stale Turbopack cache â€” `rm -rf .next` and restart.

### 3. Test It (via the UI)

1. Open `http://localhost:3000`, log in with `admin` / `changeme`
2. "Remember that my name is Matthew" â†’ should save it
3. "What is my name?" â†’ should recall it
4. "Search for the latest AI news" â†’ should call DuckDuckGo and summarize
5. Email: "list my inbox" / "read email 1" / "draft an email to X saying Y, then send it"

Expect occasional failures per the Known Issue above â€” retry or rephrase, or test the tool directly (next section) to confirm whether it's the model or an actual bug.

### Direct tool testing (bypass the flaky model)

To verify a tool works independently of the LLM's judgment, write a throwaway script in `backend/`, e.g.:
```python
import asyncio, sys
sys.path.insert(0, ".")
from tools.email import list_inbox
print(asyncio.run(list_inbox(5)))
```
Run with `.venv\Scripts\python.exe script.py`, then delete it. This is how every tool was verified this session â€” don't trust the chat UI alone to tell you whether a tool is broken.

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
                    localhost URL (kept from the paused Phase 5 attempt â€”
                    harmless for pure localhost use too).

backend/
  main.py          FastAPI app â€” CORS, rate limiting, /health /me /chat.
                    Runs localhost-only again (--host 0.0.0.0 was reverted
                    when Phase 5 paused). lifespan() still warns on startup
                    if JWT_SECRET/JARVIS_PASSWORD are still defaults.
  config.py        All env vars (pydantic-settings). .env path resolved from
                    __file__, not cwd â€” see Bugs Fixed.
  auth.py          JWT login + get_current_user dependency
  agent.py         LiteLLM calls, tool loop (3 rounds, fails clean on
                    exhaustion), system prompt with injected facts
  memory.py        aiosqlite â€” conversations + facts tables
  voice.py         Local Whisper STT + Piper TTS (Phase 4)
  tools/
    __init__.py    TOOLS registry {name: callable}
    search.py      DuckDuckGo search via `ddgs` package (not duckduckgo_search
                    â€” renamed upstream, breaking API change)
    computer.py    Placeholder â€” Phase 3
    email/
      base.py      EmailProvider abstract base (list_inbox/read_email/draft/send)
      gmail.py     GmailProvider â€” stdlib imaplib/smtplib, app password auth,
                    drafts held in-memory keyed by UUID (not Gmail's real
                    Drafts folder â€” simplest design, doesn't survive restart)
      __init__.py  Async tool wrappers + provider instantiation from config
```

---

## Key Decisions (don't relitigate without new information)

- **Python backend** â€” community consensus for AI agents, best LiteLLM/tool ecosystem
- **LiteLLM** â€” single interface for Claude, OpenAI, Gemini, Ollama. Swap provider via `LLM_PROVIDER` env var, nothing else changes
- **Ollama + llama3.1:8b** â€” local, no account. `llama3.2:1b` was tried first but its tool calling was unreliable (emitted tool calls as plain text, looped without ever producing a final answer); `llama3.1:8b` fixed that specific failure mode but introduced the "calls tools it shouldn't" issue above once the toolset grew. Still the practical floor for a local CPU model.
- **`ddgs`** not `duckduckgo_search` (renamed upstream) not Tavily â€” fully open source, no API key, no account
- **No Google Fonts** â€” removed from layout.tsx, system fonts only
- **JWT from day one** â€” single-user for now, designed for multi-device later
- **No OpenClaw** â€” had fundamental prompt injection flaws and deviant behavior
- **Email via IMAP/SMTP app passwords, not OAuth2** â€” OAuth2 isn't realistic for ProtonMail (no third-party OAuth for individual developers; Bridge is the only path) and is higher-maintenance for Gmail on a single-user project (unverified-app refresh tokens expire after 7 days). App passwords stored in `.env` like other secrets, never the real account password. (`CLAUDE.md`'s security rule was updated to reflect this â€” it used to say "must use OAuth2".)
- **Tool failures degrade, don't crash** â€” `_run_tool` in `agent.py` catches all exceptions and feeds the error back to the model as a tool result, rather than 502ing the whole request
- **Loop exhaustion fails clean, doesn't retry** â€” if the model never produces text within 3 tool-call rounds, `agent.py` returns a fixed apologetic message immediately rather than forcing another completion (an earlier attempt at the latter caused the model to hallucinate fake conversation turns from the tool-call-laden history)
- **No sandbox/path restriction on Phase 3 tools, approval gating instead** â€” the user explicitly wants unrestricted file/shell/app access ("literally anything"), so the safety mechanism is a Claude-Code-style approve/deny prompt on execute/mutate tools rather than confining them to a safe directory or container. Re-litigate only if the user wants to revisit the trade-off, not by unilaterally adding a sandbox later.
- **Piper, not ElevenLabs, for TTS** â€” the roadmap originally said ElevenLabs, but that needs a paid account/API key, conflicting with the "fully open source" preference. Switched to local Piper (MIT-licensed, no account) once this was flagged and confirmed with the user. `faster-whisper` for STT was already open-source-compatible and didn't need to change.
- **Voice is push-to-talk, not always-listening** â€” the user asked directly whether Phase 4 would lead to an always-listening background assistant. Answer: no, not yet â€” that needs a fundamentally different architecture (continuous capture + wake-word engine, realistically tied to the background-service/desktop-app direction discussed below, not something a browser tab does well). Push-to-talk now was a deliberate, explicit sequencing choice, not an oversight â€” don't "upgrade" it to always-listening without that conversation happening first.
- **`CORS_ORIGINS` stays an explicit allowlist, not a wildcard, even though this app's auth is Bearer-token (not cookie-based) and CORS isn't really load-bearing for its security model.** Considered relaxing it when planning Phase 5 since a remote address isn't known until that's set up, but that would contradict the existing documented decision ("only add origins you control") without a strong enough reason. Don't relax this without the user explicitly revisiting the trade-off.
- **`app_host`/`app_port`/`debug` in `config.py` remain dead config** â€” these settings exist but nothing reads them (uvicorn is launched via a plain CLI command, no `if __name__ == "__main__"` entrypoint). Surfaced during Phase 5 (briefly worked around with an explicit `--host 0.0.0.0` flag, since reverted along with the rest of that attempt â€” see Phase 5 section). Mentioned here so future-you doesn't assume changing `APP_HOST` in `.env` does anything (it doesn't).
- **Phase 5 (remote access) — RESOLVED as Milestone C (2026-07-09), this bullet is history.** It was paused mid-build over Tailscale's setup ceremony; the eventual answer was a public Cloudflare Tunnel at `jarvis.m4tthew.org` (see the Milestone C section and `REMOTE_SETUP.md`). Original pause context, kept for the record: the user found Tailscale heavier than expected and dropped the phone goal while the approach was reconsidered; the `--host 0.0.0.0` bind was reverted to localhost-only (and stayed that way — the tunnel dials out, so localhost-only is now permanent by design), while the harmless pieces (dynamic frontend API base, weak-secret startup warning) were kept.

---

## User Preferences

- **Fully open source** â€” no accounts, no paid APIs, no external service sign-ups
- **Simple over clever** â€” minimum code that solves the problem
- **Commit per feature** â€” no co-authored-by signatures on commits
- **Security first** â€” the platform is meant to be exposed to the internet eventually
- **Ask before non-trivial changes** â€” present tradeoffs, don't pick silently, especially when something contradicts a previously documented decision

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

Tool schemas (for the LLM) live in `backend/agent.py` in `_TOOLS`. The agent loops up to 3 times to handle chained tool calls; if it exhausts all 3 without producing text, it fails clean (see Key Decisions). Memory tools (`save_fact`, `forget_fact`) are handled directly in `_run_tool`; everything else dispatches through the `TOOLS` registry. `_run_tool` catches exceptions from any tool call and returns them as an error string rather than crashing. Tools in `_APPROVAL_REQUIRED` (`run_code`, `run_shell`, `write_file`, `open_app`) don't go through `_run_tool` immediately â€” see Phase 3 below for the approval pause/resume mechanism.

Adding a new tool = add file in `tools/`, register in `__init__.py`, add a `ToolDef` entry (schema, usage text, group, gating flags) in `backend/tool_registry.py` — since Milestone N, `agent.py`'s `_TOOLS`/`_TOOL_INSTRUCTIONS`/`_APPROVAL_REQUIRED`/etc. are derived from that registry. Be aware: adding more tools makes the small local model worse at deciding when to call them (see Known Issue) â€” this isn't a reason to avoid adding tools, just something to expect.

---

## Phase 2 â€” Email

Gmail is implemented via `GmailProvider` (`backend/tools/email/gmail.py`) using stdlib `imaplib`/`smtplib` with an app password â€” no extra dependencies. Verified this session: `list_inbox`, `read_email`, `draft_email`, and `send_email` all tested directly against the real account, including an actual send to two external Gmail addresses.

Drafts are held in-memory in the provider instance (not Gmail's actual Drafts folder) and keyed by a generated UUID; `send_email` looks the draft up by that id. Drafts don't survive a backend restart â€” acceptable for a single-user tool where draft â†’ send happens in one session.

Requires in `.env`: `GMAIL_EMAIL`, `GMAIL_APP_PASSWORD` (generate at https://myaccount.google.com/apppasswords, requires 2-Step Verification), and IMAP enabled in Gmail settings (Settings â†’ Forwarding and POP/IMAP â†’ Enable IMAP).

ProtonMail is not implemented â€” the user doesn't have ProtonMail Bridge installed (required for IMAP access, and only available on paid Proton plans). Revisit once Bridge is set up; it would plug into the same `EmailProvider` interface (`backend/tools/email/base.py`) alongside Gmail.

---

## Phase 3 â€” Computer Control + Approval Gating

Six tools in `backend/tools/computer.py`: `run_code` (python/powershell via `subprocess.run`, no `shell=True`), `run_shell` (`cmd /c <command>`), `read_file`, `write_file`, `list_dir`, `open_app` (`cmd /c start "" <name>`, fire-and-forget `Popen`). `run_code`/`run_shell` enforce a 30s hard timeout (`TIMEOUT_SECONDS` in `computer.py`) â€” verified directly by running a 35s `Start-Sleep` and confirming it's killed at 30s.

No path/sandbox restriction was requested â€” these tools operate on any absolute path, same as a real shell would. The safety valve instead is **approval gating**: `run_code`, `run_shell`, `write_file`, and `open_app` (the execute/mutate tools) pause before running and require an explicit approve/deny from the user, mirroring Claude Code's permission-prompt model. `read_file`/`list_dir` are read-only and auto-run, same risk tier as `list_inbox`/`read_email`.

**Why this exists:** the project is meant to be exposed to the internet eventually behind a single shared password (see Security rules in `CLAUDE.md`). Unrestricted shell/code execution with no confirmation step would mean a compromised password = full machine access with no friction. This was a deliberate trade-off discussion with the user, not an assumption.

**How it works:** `agent.py`'s tool-call loop was refactored from a single `for _ in range(3)` loop into a resumable state machine:
- `_ChatState` â€” holds the session id, the in-flight `litellm` kwargs (mutated in place as tool results are appended), and a round counter.
- `_process_tool_calls(state, tool_calls)` â€” runs queued tool calls one at a time; safe ones execute immediately, the first risky one stops processing and returns a `ChatResult` carrying an `ApprovalRequest` (uuid + human description from `_describe_action`).
- `_PENDING: dict[str, _PendingApproval]` â€” module-level in-memory store (same pattern as the Gmail in-memory draft store) holding the paused state, the specific tool call, and any other tool calls still queued in that round.
- `resolve_approval(approval_id, approved)` â€” pops the pending entry, runs (or synthesizes a denial result for) the tool, appends the result, and resumes processing â€” which may hit another risky call in the same round (pauses again) or fall through to `_run_rounds` to let the model continue.
- `main.py` exposes this via `POST /chat/approve` (`{approval_id, approved}`), returning the same `ChatResponse` shape `/chat` does â€” which itself gained two optional fields (`approval_id`, `approval_description`) so the frontend can tell a normal reply apart from a pending approval.

**Known limitation (accepted):** `_PENDING` is in-memory only â€” a backend restart or a page refresh mid-approval loses the pending prompt with no recovery path. Same trade-off already accepted for Gmail drafts; revisit only if it becomes a real problem.

**Verified this session:**
1. Direct tool tests bypassing the LLM (per the established "Direct tool testing" convention below): `run_code`, `run_shell`, `write_file`/`read_file` round-trip, `list_dir`, `open_app("notepad")` (confirmed the real process appeared in `tasklist`), and the 30s timeout actually firing.
2. A monkeypatched unit test of the approval state machine itself (faked `litellm.acompletion` so it doesn't depend on whatever model is configured): safe + risky calls mixed in one round, approval executing the tool, denial blocking it (confirmed the file was never created).
3. Full end-to-end test against the real running backend (`ollama`/`llama3.1:8b`) via raw HTTP calls mirroring exactly what the frontend does: asked Jarvis to run a shell command, got back `approval_id` + description with nothing executed yet, approved it, got the real output back. The model then (per the existing Known Issue below) chained a second, hallucinated `write_file` call on a nonexistent path â€” the system correctly paused on that one too rather than ever auto-running it. Denied it; the model looped back to asking to run the shell command again (model flakiness, not a bug in the approval logic) â€” denied that too, which correctly exhausted the round budget and fell through to the existing clean-failure message.
4. Frontend: `npx tsc --noEmit` passes with no errors. **Update from a later session: the real browser click-through happened.** Approving a queued shell command worked correctly end-to-end; the model then chained a second, unapproved risky call which correctly paused again rather than auto-running (matches the test above) â€” confirms the UI path matches the HTTP-level behavior already verified.

---

## Phase 4 â€” Voice (Local Whisper STT + Local Piper TTS)

`backend/voice.py`: `faster-whisper` (`base` model, CPU, `int8` compute type) for STT, `piper-tts` (`en_US-lessac-medium` voice) for TTS. Both fully local, no account â€” replacing the originally-planned ElevenLabs TTS, which conflicted with the "fully open source" preference (see Key Decisions). Exposed as two authenticated endpoints, **not** agent tools: `POST /voice/transcribe` (multipart audio â†’ `{"text": ...}`) and `POST /voice/speak` (`{"text": ...}` â†’ raw WAV bytes). Keeping voice off the agent's tool list matters â€” that list is already at 13 tools and causing the documented model-flakiness Known Issue; voice is UI input/output, the model never needs to invoke it.

**Setup (manual, one-time, not code):**
```
cd backend
pip install -r requirements.txt   # adds faster-whisper, piper-tts
python -m piper.download_voices --data-dir voice_models en_US-lessac-medium
```
This creates `backend/voice_models/en_US-lessac-medium.onnx` (+ `.onnx.json`), gitignored. `faster-whisper` downloads its own model from Hugging Face on first use (cached under `~/.cache/huggingface`) â€” no separate step needed, but the first `/voice/transcribe` call after a fresh install will be slower while it downloads.

**No system `ffmpeg` needed.** `faster-whisper` ships with `av` (PyAV), which bundles its own ffmpeg libraries. Verified directly: real `webm/opus` audio (the format the browser's `MediaRecorder` actually produces) decodes and transcribes correctly with no `ffmpeg` on PATH.

**Frontend (`page.tsx`):** a **Mic** button next to the input uses `getUserMedia` + `MediaRecorder` â€” click to start, click again (now labeled **Stop**) to stop, which posts the recorded blob to `/voice/transcribe` and fills the input box (does **not** auto-send â€” same "review before acting" reasoning as the Phase 3 approval gating, just applied to STT-accuracy risk instead of destructive-action risk). Each Jarvis reply bubble has a small **play** link that calls `/voice/speak` and plays the returned WAV via a plain `new Audio(url).play()` â€” on demand, no auto-play.

**Bug found and fixed during manual testing:** `transcribeAudio`/`synthesizeSpeech` in `api.ts` didn't handle a `401` the way `postJson` (used by `/chat`) does â€” instead of clearing the stale token and redirecting to `/login`, they just threw a generic error, so an expired token surfaced as a confusing "Error transcribing audio" / "Error generating speech" instead of bouncing back to the login screen. Fixed by extracting `handleUnauthorized(res)` and calling it in all three request functions.

**Verified end-to-end in the real browser:** recorded real speech, got an accurate transcription into the input box (not auto-sent), sent it, and played a reply back through Piper. (One send during testing hit the pre-existing "I wasn't able to complete that" Known Issue â€” unrelated to voice, same local-model flakiness as always. A `bootstrap-autofill-overlay.js` console error during login is a browser extension issue, not part of this app.)

---

## Phase 5 â€” Remote Access (started, then paused)

> **Historical.** This records the original paused Tailscale attempt. Remote access was ultimately shipped as Milestone C (Cloudflare Tunnel at `jarvis.m4tthew.org`) — see that section and `REMOTE_SETUP.md`. Kept for context on why the first approach was dropped.

Original goal: reach Jarvis from a phone over Tailscale, not just `localhost`. Built and verified the supporting code/config, then the user explicitly said to forget about the phone-connection part for now â€” Tailscale's per-device setup (install app, log into a linked account, repeat on each device) felt like more manual ceremony than it should for a single-person tool, and the user wants to reconsider the approach (e.g. a tunnel-based URL instead, or just better-automated Tailscale) before committing further. Recorded here so the next session has the full context instead of re-deriving it.

**What was built and verified, then partially reverted:**
1. Backend binding to `0.0.0.0` (confirmed via `netstat`, confirmed reachable on the LAN IP) â€” **reverted** back to localhost-only (`uvicorn main:app --reload`, no `--host`/`--port` flags) once the phone-access goal was dropped. No reason to widen LAN exposure with nothing using it.
2. Frontend already binds `0.0.0.0` by default (`next dev`, confirmed via research) â€” not a change, nothing to revert.
3. Frontend's API base URL (`frontend/lib/api.ts`) â€” was a fixed `localhost:8000` constant, now a function `apiBase()` deriving the origin from `window.location` at call time, falling back to `NEXT_PUBLIC_API_URL` if set. **Kept** â€” harmless for pure-localhost use, and the real `.env.local` had `NEXT_PUBLIC_API_URL` hardcoded (which would've silently overridden this), so that's commented out now too.
4. `main.py`'s startup warning if `JWT_SECRET`/`JARVIS_PASSWORD` are still `config.py` defaults (`.env` currently has `JARVIS_PASSWORD=changeme`) â€” **kept**, good practice independent of remote access.

**Open question for next time (not decided, don't assume an answer):** the user pushed back on Tailscale specifically as "super extra to set up" relative to "a linked account." Worth noting: Tailscale's actual per-device cost *is* "install + log into a linked account" â€” the genuinely manual part was the leftover plumbing I built around it (running `tailscale ip -4`, hand-pasting the result into `CORS_ORIGINS`). Discussed an alternative â€” a tunnel service (e.g. Cloudflare Tunnel) giving one stable URL with zero client-side app needed â€” but that trades Tailscale's private-mesh isolation (only logged-in devices can reach the machine at all) for "JWT password is the only gate, reachable by anyone with the URL." No decision made; this trade-off needs to be revisited explicitly with the user before building either direction further.

**Still true regardless of which approach is eventually chosen:** both `next dev` and `uvicorn --reload` are dev servers, not hardened for production â€” fine for personal use, but a separate future consideration either way.

---

## Phase 6 â€” Desktop App (Electron + PyInstaller)

Originally scoped as "background service via scheduled task" (auto-start backend, no manual `uvicorn`). The user rejected that mid-plan: **"Can we make it an exe like a real application? as If I have claude desktop installed or something like that"** â€” a real installer, Start Menu icon, double-click to launch, no terminal or Python venv visible at all. Rebuilt the plan around that.

**Framework choice: Electron, not Tauri.** Both need the identical "PyInstaller-bundled Python sidecar + webview" pattern, so the hardest part (bundling this backend) is identical risk either way. Electron needed zero new toolchain (project already has Node), is mature, and is literally what Claude Desktop itself uses â€” the user's own reference point. Tauri's installer-size/RAM advantage doesn't matter for a personal tool already running multi-GB local LLMs via Ollama.

**Built in four staged steps, each validated before moving to the next** (given real, named technical risk â€” PyInstaller bundling compiled/native deps like `ctranslate2`, `onnxruntime`, and PyAV's bundled ffmpeg is a known failure point):

1. **Backend bundled standalone with PyInstaller.** `backend/run_packaged.py` is the entrypoint (`uvicorn.run(app, host="127.0.0.1", port=8000)`). Built with `pyinstaller --onefile --name jarvis-backend --collect-all ctranslate2 --collect-all onnxruntime --collect-all av --collect-all litellm --collect-all tiktoken_ext --collect-all faster_whisper --collect-all piper backend/run_packaged.py`. Verified by running the resulting `.exe` standalone (no venv active) against `/health`, `/auth/login`, a real `/chat` round-trip through Ollama, `/voice/speak`, and `/voice/transcribe` â€” all passed.

   **Real bug found and fixed along the way:** `config.py` (`_ENV_FILE`) and `voice.py` (`_PIPER_MODEL_PATH`) both resolved paths via `Path(__file__).parent`, which breaks under PyInstaller â€” `__file__` resolves into the temp/`_internal` bundle directory, not the real project folder. `.env` silently fell back to class defaults (masked at first because `LLM_PROVIDER` happened to need checking specifically to notice â€” confirmed via a tiny standalone debug exe printing the resolved path). For `voice.py`, the failure mode was much more confusing: `PiperVoice.load()` raised `FileNotFoundError` for the missing model, but that exception occurred *inside* a `with wave.open(...)` block, so on unwind, `wave.Wave_write.close()` raised its own error ("# channels not specified") because the format was never set â€” and *that* secondary exception replaced the original in the traceback, surfacing as a misleading 502. Root cause confirmed via an isolated PyInstaller-bundled debug script that printed the actual resolved paths and existence checks at each step. Both files now special-case `if getattr(sys, "frozen", False):` to fall back to this machine's fixed absolute path â€” deliberate, since this stays a single-machine app, not designed for arbitrary install locations.

2. **Frontend exported as static.** `frontend/next.config.ts` â†’ `output: "export"`. This app is fully client-rendered against a separate backend API (no Next.js server features in use), so nothing was lost. **Found during verification:** the static export's asset paths are root-relative (`/_next/...`), which break under `file://` â€” and App Router's client-side navigation also fetches RSC payloads via root-relative URLs, making `file://` loading fundamentally unreliable for an App Router export (not just an initial-load problem). Decided: serve the export over a local HTTP server inside Electron instead of `file://` â€” the standard, robust pattern for this combination.

3. **Electron shell.** New `desktop/` directory; `main.js` spawns the backend (dev: `python run_packaged.py`; packaged: the bundled exe via `extraResources`), serves the static export through a small built-in HTTP server, polls `/health` before creating the `BrowserWindow` (not a guessed timeout), and kills the backend on quit. Verified with a real native window â€” confirmed visually via screenshot, then drove the actual login form (after OS-level mouse/keyboard simulation proved unreliable due to Windows blocking `SetForegroundWindow` from a background process â€” worked around using `electron-builder`'s `webContents.executeJavaScript` to fill and submit the form directly in the renderer's own JS context).

   **Real bug found and fixed:** the window must load `http://localhost:3000`, not `http://127.0.0.1:3000` â€” the backend's `CORS_ORIGINS` allowlist (`["http://localhost:3000"]`) is origin-exact, and the two are different origins to the browser even on the same machine. The failure mode was non-obvious: the backend logged `200 OK` for the login POST (the request really did reach the server and succeed), but the browser silently blocked the page's JS from reading the response, surfacing only as a generic "Invalid username or password" in the UI with the real cause (`TypeError: Failed to fetch` + a CORS error) visible only in the renderer console.

4. **Real installer.** `desktop/package.json`'s `build` config drives `electron-builder` (NSIS target), bundling the Stage 1 backend exe and Stage 2 static export as `extraResources`. **Environment note:** building it needs Windows Developer Mode enabled once â€” `electron-builder` needs symlink permission to extract an unused macOS code-signing helper package even for a plain unsigned Windows build, and fails with "Cannot create symbolic link: A required privilege is not held by the client" otherwise. Verified for real, not just "build succeeded": ran the actual installer (`Jarvis Setup 1.0.0.exe /S`), confirmed it created `Jarvis.lnk` in the Start Menu and installed to `AppData/Local/Programs/jarvis-desktop`, then launched via that shortcut â€” the installed app spawned its bundled backend, served its bundled frontend, and landed on the real authenticated chat UI.

**Voice models are not bundled into the installer** â€” `backend/voice_models/` still needs the existing one-time `piper.download_voices` step on first run, same as dev. Keeps the installer smaller; revisit only if first-run setup friction becomes a real complaint.

---

## Phase 7 â€” Memory Summarization + Personality

**Memory:** decided to try conversation summarization before reaching for a vector store (the "no vector store" stack note was found to have never been deliberately reconsidered, just never revisited â€” reopened the question, chose to try the simpler approach first). Implementation needed one prerequisite fix first: `sessionId` in `page.tsx` is plain React state, never persisted to `localStorage`, so every page reload silently started a brand-new session â€” `get_history(session_id)` only ever saw messages from the current tab's lifetime, making any summarization meaningless. Raised this with the user along with the fix: collapse to a single continuous session (no per-tab/device separation â€” there's no "new chat" or conversation-list UI anyway). User's immediate, good pushback: wouldn't one continuous session bloat context forever? No â€” that's exactly what summarization prevents, and is why the two pieces were tackled together.

- `main.py`: `session_id = body.session_id or DEFAULT_SESSION_ID` (`"main"`) instead of a random uuid. No frontend changes needed â€” it already just relays back whatever `session_id` the backend returns.
- `memory.py`: new `summary` table (`session_id, content, last_summarized_id, updated_at`). New functions `get_summary`, `get_summary_cursor`, `save_summary`, `get_messages_since(session_id, after_id)`.
- `agent.py`: `_maybe_summarize(session_id, settings)` â€” once 10+ messages have aged past the most-recent-20 raw-history window (`_KEEP_RAW`/`_SUMMARIZE_TRIGGER`), folds them into the existing summary via a plain completion call (no `tools` kwarg â€” sidesteps the tool-calling Known Issue below entirely). Cursor-tracked so the same messages never get re-summarized. Called in `chat()` right after saving the user's message, before building the system prompt, so a freshly-updated summary is reflected in the same request that triggered it. `_build_system_prompt` now takes `session_id` and includes the summary alongside facts.
- **Verified directly** (same "bypass the flaky model" convention used elsewhere): a throwaway script seeded realistic fake conversation turns, confirmed summarization doesn't trigger too early, does trigger at the right threshold, doesn't double-summarize on a repeat call with no new aged-out messages, and that `get_history` stays unaffected (still last 20 raw). First attempt with meaningless placeholder text (`"message 0"`, `"message 1"`, ...) produced a useless summary ("there are no new messages") â€” not a bug, just garbage-in-garbage-out; re-tested with realistic content and got an accurate, coherent summary. Also found the model added an unwanted "Here's the updated summary:" preamble that would've leaked into the system prompt â€” fixed by explicitly instructing the summarization prompt to reply with only the summary text, no preamble.

**`memory.md` export:** a new ask mid-session â€” an auto-generated, human-readable `backend/memory.md` (gitignored) showing current facts + the rolling summary, written by `memory.export_memory_md(session_id)` every time the system prompt is built. SQLite stays the real source of truth; explicitly **not** meant to be hand-edited or parsed back in â€” confirmed this scope with the user before building (the alternative â€” markdown as the actual source of truth â€” was considered and rejected as more fragile for no real benefit here).

**Flagged, not fixed:** `memory.py`'s `_db_path()` (and the new `_MEMORY_MD_PATH`) use the same `Path(__file__).parent`-relative pattern that broke under PyInstaller in Phase 6 (fixed there in `config.py`/`voice.py`, not here â€” out of scope, Phase 7 doesn't touch the packaged desktop app). Revisit if the packaged app ever needs Phase 7 features.

**Personality:** `_BASE_SYSTEM_PROMPT`'s opening lines (previously "direct, efficient, capable") replaced with a more concrete JARVIS persona â€” drafted from specific recognizable traits (formal "sir" address, dry understated wit delivered straight, calm/precise even when reporting problems, voices disagreement once then complies rather than re-litigating) rather than vague adjectives or verbatim movie quotes (deliberately avoided embedding literal film dialogue â€” risk of the model parroting specific lines out of context). User reviewed the exact drafted text before it went in and approved as-is. Verified directly against the running model via a raw completion call with no tools (bypassing the tool-calling flakiness): produced "I am functioning within normal parameters, sir." for a greeting, and a dry, in-character pushback ("That's a rather... drastic approach, sir.") when asked about something unwise.

---

## Future Direction â€” Background Service / Any-Device Access

The user's longer-term vision: Jarvis should run continuously in the background (like a desktop app, e.g. Claude Desktop) and eventually be reachable from a phone, not something you manually start in a terminal. The desktop-app half of this is now **built** (Phase 6, above â€” Electron + a real Windows installer, not just a PWA or scheduled task, per the user's explicit "make it an exe like a real application" redirect). The phone-reachability half is still open:
- Phase 5 (remote access) â€” shipped as Milestone C (Cloudflare Tunnel); phone access points at the same backend, and the PWA (Phase 8) rode along.
- Explicitly **not** the same thing as "always-listening voice" (see Key Decisions) â€” always-listening needs this background-service foundation, but building the foundation doesn't imply always-listening should follow automatically; that's a separate decision.
- Sequencing decision so far: the user chose to do Phase 4 (push-to-talk voice) before any of this, rather than building the background-service foundation first.

This is now formalized into Phases 8â€“10 below (Phase 6 and Phase 7 have both graduated from "planned" to "done") â€” this section stays as the narrative "why," the table in `CLAUDE.md` and the breakdown below are the concrete "what."

---

## Phase 8 â€” PWA Wrapper (Done via Milestone C)

> **Resolved.** Originally deferred (below); ultimately shipped with Milestone C once remote access existed, since installing on a phone was its only genuinely new value over the Phase 6 Electron app. See the Milestone C section and CLAUDE.md's "PWA wrapper" section.

Original deferral rationale, kept for the record: a PWA's main benefit (installable, app-like UI) was redundant with Phase 6's real Electron installer on this same machine, and installing on a *phone* needed Phase 5 (remote access) resolved first, since a phone can't usefully install something pointing at `localhost`.

---

## Phase 9 â€” Proactive Reminders/Scheduling

**Delivery design:** rejected a backend timer loop, WebSocket, or Electron-main-process/IPC approach in favor of the simplest option â€” the frontend (`page.tsx`) polls `GET /reminders/due` every 30s and fires a standard Web Notification (`Notification` API) for whatever's returned. This works in both a plain browser tab (dev) and Electron's renderer (Chromium-based) with zero Electron-specific code, since Phase 8 was deferred and the renderer keeps running as long as the app isn't fully quit (even minimized). `memory.get_due_reminders()` marks rows delivered in the same call that returns them â€” no separate ack endpoint, accepted as fine for a personal tool (a crash between fetch and notification just means a missed reminder, not a real failure mode worth guarding against).

**Creation design:** three new agent tools â€” `create_reminder`, `list_reminders`, `cancel_reminder` â€” handled inline in `agent.py`'s `_run_tool`, same tier as `save_fact`/`forget_fact` (not approval-gated, matches the existing pattern for `memory.py`-backed tools rather than adding a new `tools/` module).

- `memory.py`: new `reminders` table (`id, message, fire_at, delivered, created_at`, no `session_id` â€” reminders aren't session-scoped, consistent with Phase 7's single-relationship model). New functions `create_reminder`, `list_reminders`, `cancel_reminder`, `get_due_reminders`.
- `agent.py`: three new tool schemas; `_build_system_prompt` now includes `f"Current date and time: {datetime.now().isoformat()}"` so the model can resolve relative phrasing ("in 30 minutes," "tomorrow at 9am") into an absolute timestamp itself.
- `main.py`: `GET /reminders/due`, same auth/rate-limit pattern as every other endpoint.
- `frontend/lib/api.ts` / `page.tsx`: `getDueReminders` wrapper + a 30s-interval `useEffect` that requests `Notification` permission once and fires a notification + appends a chat message for each due reminder.

**Real bug caught before testing:** the first draft of `get_due_reminders()` compared `fire_at <= CURRENT_TIMESTAMP` in SQL. SQLite's `CURRENT_TIMESTAMP` is UTC and space-separated (`2026-06-18 16:00:00`); the model is told to produce local-time, `T`-separated ISO strings (`2026-06-18T16:00:00`). Lexicographic string comparison between those two formats is wrong (`' '` sorts before `'T'`), so reminders would have compared incorrectly â€” and the timezone itself would also be wrong (UTC vs. local). Fixed by computing the "now" comparison value in Python (`datetime.now().isoformat()`) in the exact same format the model produces, never touching SQLite's `CURRENT_TIMESTAMP` for this.

**Verification:** a direct script test (bypassing the model) confirmed create â†’ due-detection â†’ non-redelivery â†’ cancel â†’ list all behave correctly. Re-verified the same sequence against the real running backend over HTTP (`curl` against `/reminders/due` with a real JWT), including confirming a delivered reminder isn't returned twice. **Not independently confirmed:** the actual browser-side `Notification` firing â€” an attempt to drive this with simulated mouse/keyboard input hit the same Windows foreground-window-stealing issue documented in Phase 6 (clicks landed on the wrong window instead of the browser's login form), so this was abandoned rather than risk further stray input. The frontend code type-checks cleanly and follows the same `useEffect`/polling conventions already used elsewhere in `page.tsx`; confidence in it is based on code review, not a visual browser confirmation. If you want to confirm it yourself: both dev servers were left running (`localhost:3000` / `:8000`), just log in and wait for a scheduled reminder.

---

## Phase 10 â€” Always-Listening Voice (Wake Word)

**Wake-word engine decision:** chose `openwakeword` over Picovoice Porcupine specifically to preserve the no-account precedent Phase 4 set (Piper over ElevenLabs) â€” the user's explicit constraint was "no cloud/third-party service," not "no continuous audio." Confirmed directly: the user is fine with the mic streaming continuously to the (local) backend; the actual requirement is "only respond when addressed," not "audio never leaves the renderer." Honest downsides of openwakeword were surfaced before building: its pretrained models are trained mostly on synthetic TTS speech rather than large real-voice datasets (higher false-accept/false-reject rate than commercial engines), it has no echo cancellation (Jarvis's own spoken replies near the mic could plausibly confuse detection), it's a much smaller open-source project, and tuning was expected to need at least one real-world round after the first live test.

**Wake phrase:** only `hey_jarvis` exists as a pretrained model (the full official list is `alexa`, `hey_mycroft`, `hey_jarvis`, `hey_rhasspy`, `timer`, `weather`) â€” a bare "Jarvis" wake word would need training a custom model from scratch (synthetic speech generation + classifier training), which the user explicitly deferred to a new **Phase 11**, not attempted here.

- `backend/voice.py`: `_wakeword()` (cached, same pattern as `_whisper()`/`_piper()`) loads `hey_jarvis_v0.1.onnx` via `inference_framework="onnx"` (the library's `tflite` default isn't usable â€” no tflite runtime is installed in this venv, only `onnxruntime`). `predict_wakeword()`/`reset_wakeword()` wrap it. New `transcribe_pcm()` feeds raw PCM directly to the existing whisper model as a normalized float32 array (no temp-file round-trip, unlike the webm-blob push-to-talk path).
- `backend/auth.py`: extracted `verify_token(token, settings)` out of `get_current_user`'s body â€” needed because a browser `WebSocket` can't set an `Authorization` header, so auth for the new endpoint comes from a `?token=` query param instead, verified with the same logic.
- `backend/main.py`: new `GET /voice/listen` WebSocket. Per-connection state machine (`listening` â†’ `awake` â†’ `processing` â†’ back to `listening`), entirely in-memory: feeds 16kHz mono int16 PCM frames into the wake-word model while listening; on detection, buffers audio and watches RMS-energy silence (~1.2s, or an 8s safety cap) to know the command finished, then runs `transcribe_pcm()` and sends the transcript back â€” or silently returns to `listening` on an empty transcript, guarding against false wake-word triggers on background noise producing junk messages.
- `frontend/public/pcm-worklet.js`: new `AudioWorkletProcessor` that buffers mic samples into the 1280-sample (80ms) frames openwakeword expects before posting to the main thread. `page.tsx` converts each frame to int16 PCM and sends it as a binary WebSocket frame; `AudioContext` is requested at 16kHz directly so the browser/OS handles resampling, no manual resampling math needed.
- `page.tsx`: new "Always Listen" toggle next to the existing push-to-talk Mic button (new mode, not a replacement). The shared "send a message and handle the response" logic was extracted from `handleSubmit` into `sendUserMessage()` so the wake-word path can reuse it exactly rather than duplicating it. A `handleWakeTranscriptRef` (always reassigned to the latest closure via a plain `useEffect`) is what the WebSocket's `onmessage` calls â€” needed because the socket and its handlers are set up once when always-listening starts, so without this indirection they'd close over stale `loading`/`pendingApproval`/`sessionId` values from that moment instead of the current render's. Only for this wake-word-triggered path, Jarvis's reply auto-plays via the existing TTS flow (`handleSpeak`) â€” the one deliberate exception to Phase 4's "TTS playback is always manual," scoped narrowly to the hands-free loop where auto-play is the entire point.
- `requirements.txt`: added `openwakeword` + `numpy` (numpy was already a transitive dependency via `faster-whisper`/`ctranslate2`, now used directly).
- One-time model download (same convention as Piper's `piper.download_voices` step): `python -c "from openwakeword.utils import download_models; download_models(['hey_jarvis'], target_directory='voice_models')"` from `backend/`.

**Real bug caught before testing:** identical in spirit to the Phase 9 timestamp bug â€” almost reused SQLite/library defaults that would have silently broken across formats. Caught early through deliberate verification, not from a live failure.

**Verification:**
- **Part A (wake-word model):** verified directly â€” synthesized "Hey Jarvis" and several unrelated phrases via the existing Piper TTS, fed them through the loaded model. Real phrase scored ~0.99â€“0.998; unrelated phrases scored ~0.0; a deliberately confusable near-miss phrase ("Javis hey Jarviss") scored ~0.50 â€” informed setting `WAKEWORD_THRESHOLD = 0.6`, comfortably above the near-miss and below the real hit. `transcribe_pcm()` verified against a known synthesized phrase.
- **Part B (WebSocket state machine):** verified directly with a Python WebSocket test client streaming a synthesized "hey jarvis ... command" PCM file in chunks against the real running backend â€” confirmed `awake`/`processing`/`transcript` messages arrive in the right order with the right text. One false alarm during this: the test initially appeared to fail with no transcript ever arriving, but the server log (once stdout buffering â€” `python -u` â€” was enabled to actually see it) showed the backend transcribed correctly; the test client itself was just closing the connection before the real whisper-inference latency had elapsed. Fixed the test's wait time, not the implementation â€” a test-harness bug, not a product bug.
- **Part C (frontend):** type-checked and lint-clean (one pre-existing, unrelated lint warning on line 44 noted but not touched â€” Phase 1's token-loading effect, not something this phase introduced). **Not independently confirmed:** the actual live "say hey jarvis into a real microphone in the browser" loop â€” there's no way to inject fake microphone audio into a real `getUserMedia()` stream without external tooling, and Phase 9 already established that simulated OS-level clicks are unreliable in this environment. This needs your hands-on test, and given the honest downsides above (synthetic-data-trained model, no echo cancellation), expect to need at least one round of tuning `WAKEWORD_THRESHOLD`/`_SILENCE_RMS_THRESHOLD`/`_SILENCE_FRAMES_TO_STOP` in `main.py`/`voice.py` after trying it live.

---

## Phase 11 (planned, not yet started)

- **Phase 11 â€” Custom "Jarvis"-only wake word.** Phase 10 uses the pretrained `hey_jarvis` model since that's the closest thing openwakeword ships out of the box; the user wants the wake word to just be "Jarvis" (no "hey"), which doesn't exist pretrained. Getting there needs training a custom model from scratch â€” generating synthetic speech samples of "Jarvis" across many voices/accents and training a classifier on them â€” a real separate effort, deliberately deferred rather than folded into Phase 10's already-large scope.

---

## Phase 18 â€” Task/Todo Management

**Problem solved:** Reminders are time-triggered ("remind me at 3pm") â€” tasks are completion-tracked ("add this to my to-do list", "what's left on my list", "mark X done"). Different mental model, different storage â€” the existing `reminders` table is the wrong place for tasks that have no due date and live until explicitly completed.

**Decision made:** Kept simple â€” `status` is `pending`/`done` only, no priority levels or due dates. Same inline-`_run_tool` pattern as reminders; no new `tools/` module. Completed tasks stay in the DB queryable as `done`; they're not deleted.

- `memory.py`: new `tasks` table (`id`, `title`, `description`, `status`, `created_at`, `completed_at`). `create_task`, `list_tasks(status="pending"|"done"|"all")`, `complete_task` â€” the last only matches `status = 'pending'` rows so calling it twice returns `False` the second time, matching `cancel_reminder`'s pattern.
- `agent.py`: 3 new inline handlers in `_run_tool` (after `cancel_reminder`), 3 new schemas in `_TOOLS` (before `screenshot`), one sentence appended to `_TOOL_INSTRUCTIONS`.
- No new `tools/` module, no new `requirements.txt` entries, not in `_APPROVAL_REQUIRED`.

**Verified:** 30/30 tests pass (3 new memory tests + 1 new agent test). Direct tool round-trip: `create_task` â†’ `list_tasks` â†’ `complete_task` â†’ `complete_task` again (returns `False`) â†’ `list_tasks(status="done")` â€” all correct.

---

## Phase 19 â€” Notes System

**Problem solved:** `facts` is key-value, max a sentence or two, injected into every prompt. There's nowhere to store longer-form content â€” meeting minutes, a research snippet, a multi-paragraph idea â€” without bloating every subsequent system prompt.

**Decision made:** 4 tools (`create_note`, `list_notes`, `read_note`, `delete_note`) rather than 5 (dropped `update_note` since `create_note` upserts, same as `save_fact`). Notes are fetched on-demand via `read_note`, never injected into the system prompt â€” intentional to avoid context bloat for long bodies.

- `memory.py`: new `notes` table (`id`, `title` UNIQUE, `body`, `created_at`, `updated_at`). `create_note` upserts on title conflict (same pattern as `save_fact`). `list_notes` returns titles only ordered newest-first. `read_note(title)` returns body or `None`. `delete_note(title)` returns `True`/`False`.
- `agent.py`: 4 inline handlers in `_run_tool` (after `complete_task`), 4 schemas in `_TOOLS` (before `screenshot`), one sentence appended to `_TOOL_INSTRUCTIONS`.
- No new `tools/` module, no new `requirements.txt` entries, not in `_APPROVAL_REQUIRED`.

**Verified:** 33/33 tests pass (2 new memory tests + 1 new agent test). Direct round-trip: create â†’ list â†’ read â†’ upsert â†’ read (updated) â†’ delete â†’ delete again (False) â†’ read missing (None) â€” all correct.

---

## Phase 20 â€” Contacts

**Problem solved:** `save_fact` can hold "Alice's email is alice@example.com" but there's no structure â€” can't list all contacts, can't pull everything known about a person, can't update one field without rewriting the whole entry.

**Decision made:** `create_contact` creates only (returns False on duplicate name, no upsert â€” callers use `update_contact` for modifications). `update_contact` supports partial updates via dynamic SQL (only the fields explicitly passed are changed, rest unchanged). 5 tools total.

- `memory.py`: new `contacts` table (`id`, `name` UNIQUE, `email`, `phone`, `relationship`, `notes`, `created_at`, `updated_at`). `create_contact` returns `False` on duplicate (catches unique constraint, no exception surfaces). `update_contact` builds dynamic `SET` clause from non-None kwargs. `list_contacts` returns name + relationship only; `get_contact` returns all fields.
- `agent.py`: 5 inline handlers in `_run_tool` (after `delete_note`), 5 schemas in `_TOOLS` (before `screenshot`), one sentence appended to `_TOOL_INSTRUCTIONS`.
- No new `tools/` module, no new `requirements.txt` entries, not in `_APPROVAL_REQUIRED`.
- Existing facts about people are not migrated â€” they stay as-is.

**Verified:** 37/37 tests pass (3 new memory tests + 1 new agent test). Direct round-trip: create â†’ duplicate create (False) â†’ list â†’ get â†’ partial update (phone only, email unchanged) â†’ delete â†’ get missing (None) â€” all correct.

---

## Phase 21 â€” Better Voice (Kokoro TTS)

**Problem solved:** Piper (`en_US-lessac-medium`) was functional but noticeably robotic for conversational use. Kokoro (`kokoro-onnx`) is a higher-quality neural TTS â€” fully local, ONNX-based, Apache 2.0 â€” same "no account, no API key" criterion Phase 4 established when it chose Piper over ElevenLabs.

**Decision made:** Voice chosen: `bm_george` (British male â€” thematically appropriate for Jarvis, hardcoded as `_KOKORO_VOICE` constant in `voice.py`, not a config setting). Piper stays in `requirements.txt` and `voice.py` as a fallback for when Kokoro model files aren't downloaded, consistent with the project's graceful-degradation convention for optional model files.

**Implementation â€” `backend/voice.py` only (no other code files changed):**
- `from kokoro_onnx import Kokoro` added at top (alongside existing `from piper import PiperVoice`, which stays for the fallback path).
- `_KOKORO_MODEL_PATH`, `_KOKORO_VOICES_PATH`, `_KOKORO_VOICE` constants added after `_PIPER_MODEL_PATH`.
- `_kokoro()` â€” `@lru_cache` loader, same pattern as `_whisper()`/`_piper()`/`_wakeword()`. Never called if Kokoro model files are absent.
- `_samples_to_wav(samples, sample_rate)` â€” converts Kokoro's `float32` output (samples in `[-1, 1]`, 24000 Hz sample rate) to WAV bytes via `io.BytesIO`, no temp file (cleaner than the Piper path).
- `_synthesize_sync()` â€” checks `_KOKORO_MODEL_PATH.exists() and _KOKORO_VOICES_PATH.exists()` at call time; if true, uses Kokoro; otherwise falls through to the existing Piper path unchanged.
- `synthesize(text) â†’ bytes` (the async wrapper) and everything in `main.py` are unchanged.
- `requirements.txt` gained a `# Phase 21` section: `kokoro-onnx>=0.5.0`. `piper-tts` line untouched.

**Model download (one-time, same convention as Piper/openwakeword):**
```powershell
# From backend/
Invoke-WebRequest -Uri "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx" -OutFile "voice_models\kokoro-v1.0.onnx" -UseBasicParsing
Invoke-WebRequest -Uri "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin" -OutFile "voice_models\voices-v1.0.bin" -UseBasicParsing
```
Files: `kokoro-v1.0.onnx` (~325 MB) + `voices-v1.0.bin` (~28 MB). Both gitignored (inside `backend/voice_models/`). An `int8` quantized model (`kokoro-v1.0.int8.onnx`, ~88 MB) exists at the same release URL if memory is a concern â€” swap the filename constant in `voice.py`.

**PyInstaller note (future Phase 6 rebuild):** the existing pyinstaller command in `CLAUDE.md` will need `--collect-all kokoro_onnx --collect-all espeakng_loader --collect-all phonemizer` added. Not done in this phase â€” no installer rebuild was needed.

**Verified:**
1. Direct synthesis test bypassing the server: `_synthesize_sync("Good morning, sir.")` returned 182,316 bytes of valid WAV audio with the Kokoro path.
2. Fallback test: with `kokoro-v1.0.onnx` temporarily renamed, the same call returned 48,684 bytes via the Piper path with no error.
3. `pytest` â€” all 37 backend tests pass (voice.py has no automated tests per Phase 14's scope decision; the regressions that matter are the agent/memory/main tests).
4. Audio quality: noticeably more natural than Piper â€” confirmed by playing the output WAV directly.

---

## Phase 22 â€” Screen Monitoring

**Problem solved:** Phase 16 added on-demand screenshots as a one-shot agent tool. A different use case is periodic autonomous checking â€” "tell me when my build finishes", "alert me if an error appears on screen". That needs a background loop, not a one-shot tool call invoked per-message.

**Decision made:** one watch at a time, in-memory, one-shot semantics (fires once then clears itself). Minimum 300s interval enforced â€” vision inference on CPU takes 2â€“4 min; a shorter floor would queue up checks faster than they complete. Alert delivery reuses `memory.create_reminder()` so the existing `/reminders/due` frontend polling path delivers the notification with zero new endpoints or frontend changes. `watch_screen` is approval-gated (persistent background desktop surveillance warrants a confirm step); `clear_screen_watch` is not.

**Implementation â€” `backend/agent.py` + `backend/main.py` only:**
- `_SCREEN_WATCH: dict | None` â€” module-level state (`{condition, interval_seconds, last_checked}`). `_set_screen_watch()` wraps the `global` assignment so multiple `global` declarations across branches (a Python SyntaxError if the name was used before the declaration elsewhere in the same function) don't cause an error.
- `watch_screen` added to `_APPROVAL_REQUIRED`. `_describe_action()` reports the clamped interval in the approval description.
- `_check_screen_condition(condition, image_b64, settings)` â€” direct `litellm.acompletion()` call with the vision model (same `_resolve_model(settings, has_image=True)` path Phase 16 uses). Prompt: "Answer only YES or NO: Is the following condition currently true or visible on screen?"
- `_screen_monitor_loop()` â€” asyncio coroutine that sleeps 10s between ticks. When a watch is active and the interval has elapsed, captures a screenshot via `tools.computer.screenshot`, calls `_check_screen_condition`, and on YES clears the watch and fires `memory.create_reminder(f"Screen alert: {condition}", datetime.now().isoformat())`.
- `start_screen_monitor()` â€” called in `main.py`'s `lifespan()` after `memory.init_db()`, stored on `app.state.screen_monitor`, cancelled and awaited in teardown.
- `clear_screen_watch` inline handler in `_run_tool`, not gated.
- `conftest.py`'s `clear_pending` autouse fixture also resets `agent._SCREEN_WATCH = None`.
- New tests: `test_watch_screen_requires_approval` (`test_agent_approval.py`) and `test_clear_screen_watch_runs_inline` (`test_agent_chat.py`).

**Verified:** 39/39 tests pass (37 existing + 2 new). Vision call chain reaches the Ollama API correctly (screenshot captured, Pillow image conversion succeeded); the call fails only because `llava` is not pulled â€” same pre-existing gap as Phase 16's `screenshot` tool. `ollama pull llava` is required before screen monitoring will fire alerts in practice.

---

## Phase 23 â€” Local File Search / Document Q&A

**Problem solved:** Phase 3's `read_file` reads one specific file at a known path. There was no way to search across many files, find which file contains something, or extract text from a PDF without knowing its exact path.

**Decision made:** keyword search only â€” no embeddings, no vector store (consistent with Phase 7's "try simple first" over vector stores). If embedding-based semantic search is ever needed, `sqlite-vec` is the natural fit since SQLite is already the memory store â€” don't reach for a separate vector DB.

**Implementation â€” `backend/tools/document.py` (new file), `tools/__init__.py`, `agent.py`, `config.py`, `requirements.txt`:**
- `search_files(query, directory=None)` â€” `pathlib.rglob` + `re.search` (case-insensitive) over text files in the configured directory. Skips files > 1 MB; excludes `.venv`, `.git`, `node_modules`, `__pycache__`, `dist`, `build`. Returns up to 10 matching files, up to 3 snippets each (file path + line number + 120-char line). `directory` defaults to `get_settings().file_search_root`.
- `read_document(path)` â€” reads any file, extracting text via `pypdf` (pure Python, Apache 2.0) when the extension is `.pdf` (pages joined with `\n\n`), plain `read_text` otherwise. Truncates at 8000 chars (`_MAX_READ_CHARS`, same as `read_file`).
- `file_search_root: str = str(Path.home())` added to `config.py` â€” overridable via `FILE_SEARCH_ROOT` in `.env`.
- `pypdf>=4.0.0` added to `requirements.txt`.
- Both registered in `tools/__init__.py` TOOLS dict and added as schemas in `agent.py`'s `_TOOLS` array (after `read_page`). Not in `_APPROVAL_REQUIRED` â€” read-only, same risk tier as `read_file`/`list_dir`.

**No new test file** â€” per Phase 14's convention, `tools/` filesystem implementations are out of automated pytest scope. Direct verification via throwaway script confirmed: `search_files("asyncio", backend_dir)` returned 10 files with correct line snippets; `read_document("requirements.txt")` returned full file content. 39/39 existing tests still pass.

---

## Phase 24 â€” Browser Automation (Playwright)

**Problem solved:** Phase 17's `read_page` fetches and reads a page â€” read-only. No clicking, form-filling, logging in, or submitting. Phase 24 adds full browser interaction.

**Decision made (the open design question from the planned section):** credential handling â€” `browser_fill` takes whatever value the model is given, same as any other arg to `run_shell`. No special credential management. This is a single-user personal tool with local SQLite history; the user controls what they tell Jarvis to fill. The approval gate is the safety valve, same reasoning as `write_file`.

**Implementation â€” `backend/tools/browser_automation.py` (new), `tools/__init__.py`, `agent.py`, `requirements.txt`:**
- Three module-level globals: `_playwright_instance`, `_browser_instance`, `_page_instance` (all `None`). `_ensure_page()` lazily creates a browser session on first use â€” same teardownable-state pattern as `_SCREEN_WATCH`, not `@lru_cache`, because `browser_close()` needs to reset them.
- `browser_navigate(url)` â€” `page.goto(url, wait_until="domcontentloaded", timeout=15000)`.
- `browser_click(selector)` â€” `page.click(selector, timeout=5000)`.
- `browser_fill(selector, value)` â€” `page.fill(selector, value, timeout=5000)`.
- `browser_submit()` â€” `page.keyboard.press("Enter")`.
- `browser_get_text()` â€” `page.inner_text("body")`, truncated at 8000 chars.
- `browser_close()` â€” closes browser, stops playwright, sets all 3 globals to `None`.
- All sync implementations wrapped in `asyncio.to_thread` (same pattern as every other tool).
- `headless=False` â€” visible browser, appropriate for a personal desktop tool.
- `_APPROVAL_REQUIRED` expanded with 5 names: `browser_navigate`, `browser_click`, `browser_fill`, `browser_submit`, `browser_get_text`. `browser_close` is not gated â€” safe cleanup, same reasoning as `clear_screen_watch`.
- `_describe_action` has 5 new cases; `browser_fill` shows the selector, not the value (avoids surfacing passwords in the approval prompt).
- `playwright>=1.40.0` added to `requirements.txt`. One-time post-install step: `.venv\Scripts\playwright install chromium` (downloads Chromium binaries, ~150 MB â€” same convention as `piper.download_voices`/`ollama pull`).

**Test:** 1 new test in `test_agent_approval.py` â€” `test_browser_navigate_requires_approval`. 40/40 tests pass.

**Verified directly:** `browser_navigate("https://example.com")` opened a visible Chromium window, `browser_get_text()` returned the page text ("Example Domain..."), `browser_close()` closed the session. No llava or model dependency â€” these tools use the default text model only in the approval flow.

---

## Phase 25 â€” JARVIS Holographic Avatar

**Problem solved:** The Phase 12 HUD redesign gave the right color palette but the UI was still fundamentally a chat bubble interface with no visual personality.

**Decision made:** Pure canvas + Web Audio API â€” no new npm packages. Two-column layout (orb left, messages right), collapsing to single column below the `sm` breakpoint.

**Implementation â€” `frontend/app/components/JarvisOrb.tsx` (new), `frontend/app/page.tsx`, `frontend/app/globals.css`:**

- `JarvisOrb` canvas component (180px, 60fps RAF loop):
  - 5 concentric rings at radii 42/60/80/102/122px, each with own rotation speed and direction, dashed or solid. `ringAngles` stored in a `useRef` so positions persist across state transitions without visible jump.
  - 20 ambient particles on golden-angle orbits between rings. Angles in `particleAngles` ref.
  - Core radial gradient that breathes at a rate based on state; compass ticks on ring D; crosshair at center.

- `orbState` is derived (not a state variable): `loading` â†’ "thinking", `orbAnalyser !== null` â†’ "speaking", `recording || voiceState === "awake"` â†’ "listening", else "idle". Can't get out of sync with actual state.

- State-aware animation:
  - **idle**: slow rotation, gentle 6% core pulse
  - **thinking** (when `loading`): 3Ã— ring speed, ring C becomes 3 chasing arcs
  - **speaking** (when `orbAnalyser` set): 128 radial frequency bars from ring B, driven by `AnalyserNode.getByteFrequencyData` (fftSize=256)
  - **listening** (push-to-talk recording or wake-word `awake`): circular oscilloscope on ring A, amber, driven by `getByteTimeDomainData`

- `handleSpeak` upgraded: `HTMLAudioElement â†’ createMediaElementSource â†’ AnalyserNode â†’ ctx.destination`. New `AudioContext` per playback, closed in `audio.onended`. Never accumulates more than one live context (browser limit ~6).

- Layout: outer `flex-1 flex overflow-hidden` wrapper holds 220px left panel (`hidden sm:flex`, orb + 5 HUD readout rows) and `flex-1` right messages panel. Voice console / image preview / input form below, spanning full width unchanged. `HudRow` helper defined above `ChatPage` in `page.tsx`.

- `globals.css`: `orb-glow-idle` / `orb-glow-active` keyframes + classes for ambient glow on the orb container.

**Verified:** `npx tsc --noEmit` â€” zero errors. `npm run dev` â€” 596 modules compiled clean, HTTP 200 confirmed.

---

## Phase 12 â€” UI Redesign + Tool-Use Transparency

Two independent pieces, built together: a visual theme overhaul of the login/chat screens, and showing which tools fired behind each reply.

**UI redesign:** moved off plain Tailwind gray/blue to a cyan "HUD" look across `frontend/app/login/page.tsx` and `frontend/app/page.tsx`.
- `layout.tsx` loads two Google fonts via `next/font/google` â€” `Orbitron` (display/headings) and `Share_Tech_Mono` (body) â€” as CSS variables (`--font-display`, `--font-hud-mono`), applied to `<html>`.
- `globals.css` maps those variables to Tailwind utility names (`font-orbitron`, `font-hudmono`) via a `@theme inline` block, adds a fixed scanline/vignette body background, `.glow-text`/`.glow-border` (cyan text-shadow/box-shadow accents), `.hud-corner` (a `clip-path` that notches two corners for a sci-fi panel silhouette), and two pulse `@keyframes` (`hud-pulse-slow`/`hud-pulse-fast`) used by the voice-state indicator dot and the loading "Â·Â·Â·" replacement (three staggered pulsing dots).
- `page.tsx`: the old text-label Mic/Always-Listen buttons became icon-only (`MicIcon`/`EarIcon`/`SendIcon`, small inline SVGs defined in the same file â€” no icon library added) with `title`/`aria-label` for accessibility, plus a colored status dot (`VOICE_DOT_CLASS`, keyed by `VoiceState`) replacing the old plain-text-only voice status line. Voice console (mic/ear buttons + status) was pulled out of the input form into its own row above it.
- Purely cosmetic â€” no auth, chat-routing, voice-pipeline, or approval-gating behavior changed. `npx tsc --noEmit` passes clean.

**Tool-use transparency:** each Jarvis reply bubble now shows a small timestamp and, when applicable, badges naming the tools that ran to produce it (e.g. "âš™ web_search").
- `backend/agent.py`: `_ChatState` and `ChatResult` both gained `tools_used: list[str] = field(default_factory=list)`. Appended to in `_process_tool_calls` and in `resolve_approval`'s approved branch â€” specifically only when `_run_tool` actually executes (not when a call is merely queued behind a pending approval, and not on denial), so the badge reflects what really ran, not what was attempted.
- `backend/main.py`: `ChatResponse` gained `tools_used: list[str] = []`, populated by `_to_response` on both the approval and normal-reply branches.
- `frontend/lib/api.ts`: `ChatResponse` type gained `tools_used?: string[]` â€” no functional change, just typing the new field through.
- `frontend/app/page.tsx`: `Message` gained `time: number` (stamped with `Date.now()` at append time everywhere a message is pushed â€” user messages, normal replies, reminders, and the various error-fallback messages) and `tools?: string[]` (only ever set on the normal-reply path inside `handleChatResponse`, since that's the only place `tools_used` comes back from the backend with real data).
- **Verified live in a real browser** on the new machine post-transfer: login screen renders the cyan HUD theme (Orbitron font, glow, clipped-corner panel) correctly, the chat screen's icon-only mic/ear/send buttons render correctly, and a tool-triggering message produced a reply with a timestamp and a `âš™ web_search`-style badge underneath, as designed. The only friction during this test was the pre-existing Known Issue (`llama3.1:8b`'s unreliable tool-call judgment, documented above) â€” not a Phase 12 regression.

---

## Phase 13 â€” Always-On Background Service (Tray + Autostart)

**Problem solved:** Phase 9 (reminders) and Phase 10 (always-listening) only worked while the Electron window was open â€” closing it killed the backend process entirely, undermining the "proactive, runs in the background" point of both.

**Decision made (the open question this phase started with):** window-close now silently minimizes to tray, *except* the very first time ever, which shows a one-time native notification ("Jarvis is still running in the tray") so it doesn't feel like the app secretly failed to quit. Every close after that is silent. Autostart-on-login is unconditional, no settings toggle.

**Implementation, entirely in `desktop/main.js` + one `desktop/package.json` addition:**
- `mainWindow.on("close", (event) => { ... })` calls `event.preventDefault()` + `mainWindow.hide()` instead of letting the window actually close â€” this is what keeps the app alive. A module-level `isQuitting` flag (set only by the tray menu's "Quit Jarvis" item, right before `app.quit()`) is what lets a real quit bypass this interception: `app.quit()` fires every window's `close` event as part of normal teardown, so without checking the flag, the same handler would `preventDefault()` that too and the app would get stuck hidden in the tray forever.
- `createTray()` builds a `Tray` with a right-click context menu ("Open Jarvis" / "Quit Jarvis") and a left-click handler that restores the window â€” standard Windows tray-app convention.
- `showTrayNoticeOnce()` checks for an empty marker file at `path.join(app.getPath("userData"), "tray-notice-shown")` â€” if missing, shows the one-time `Notification` (Electron's **main-process** API, distinct from the browser `Notification` API Phase 9 already uses in `page.tsx`) and writes the marker. No persistence library added â€” matches the project's "simplest option" convention. A write failure is logged, not fatal, consistent with this file's existing fail-open style (e.g. `waitForBackend`'s caller).
- `app.setLoginItemSettings({ openAtLogin: true })` called once in `app.whenReady()`, unconditionally.
- `window-all-closed`'s existing teardown (kill `backendProcess`, close `staticServer`) is unchanged in body â€” it's just no longer reachable via the X button, only via the real-quit path (tray â†’ "Quit Jarvis" â†’ `isQuitting = true` â†’ window allowed to close â†’ triggers `window-all-closed`). Alt+F4 fires the same `close` event, so it's already covered with no special-casing.
- Tray/installer icon reuses the existing stock `frontend/app/favicon.ico` (confirmed via `git log --follow` to be the unmodified create-next-app default, added in scaffolding commit `89a93b2`, never custom-designed) â€” added as a new `extraResources` entry (for the dev/packaged tray icon) and `win.icon` (for the NSIS installer/exe icon) in `package.json`. Designing a real branded icon was explicitly out of scope for this phase.

**Verified live**, after stopping the leftover Phase-6-built packaged `Jarvis.exe` and the manually-started dev backend/frontend that were already running (to avoid port 8000/3000 conflicts â€” `desktop/main.js` spawns its own copies of both): launched via `npm start` in `desktop/`, confirmed no errors in the Electron log (Tray/Menu/Notification construction didn't throw), confirmed the registry `Run` key gained a new entry (dev-mode caveat: it points at the generic `electron.exe` binary rather than a real launch command, since there's no packaged exe to target yet â€” this resolves correctly once built into a real installer, where `process.execPath` is the actual `Jarvis.exe`). User then directly confirmed on-screen: tray icon appears, clicking the window's X hides it (doesn't quit) with the one-time notification firing, clicking the tray icon restores the window, and "Quit Jarvis" from the tray menu actually exits â€” confirmed via `tasklist` that both the Electron process and its spawned backend were fully gone afterward.

**Resolved after the initial test:** the window served during that test was the *static* `frontend/out` export, which predated Phase 12's HUD redesign (still showed the old plain-text theme) â€” fixed by running `npm run build` in `frontend/`, confirmed the new `out/` build's CSS now contains the HUD theme classes (`glow-text`, `hud-corner`). Didn't affect Phase 13's tray/close logic at all; just means the next installer package will reflect the current look.

---

## Phase 14 â€” Automated Test Suite

**Problem solved:** every phase before this (1 through 13) was verified with hand-written throwaway scripts that got deleted afterward. That proved the *initial* implementation worked, but nothing re-checked it â€” a future change to `agent.py`'s state machine or `memory.py`'s SQL could have silently broken Phase 3's approval gating or Phase 7's summarization with no warning.

**Decision made (the open question this phase started with):** local `pytest` only, no CI/GitHub Actions. Scope: backend-only, and within backend, the highest-value surfaces rather than exhaustive coverage â€” `memory.py` (every public function), `agent.py`'s tool-call/approval-gating state machine, `_maybe_summarize`'s cursor logic, and a few `main.py` endpoint smoke tests. Explicitly not covered: the 11 individual tools in `tools/` (network/filesystem/subprocess-heavy), `voice.py` (ML model loading), frontend.

**Implementation â€” `backend/tests/`:**
- `conftest.py` provides three pieces every other test file relies on:
  - `fake_acompletion` â€” monkeypatches `litellm.acompletion` (works because `agent.py` does `import litellm`, a module reference, not `from litellm import acompletion`) with a hand-rolled fake returning a queue of scripted responses. Uses plain dataclasses (`FakeFunction`/`FakeToolCall`/`FakeMessage`/`FakeChoice`/`FakeResponse`) shaped to exactly what `agent.py` reads (`response.choices[0].message.content`/`.tool_calls`, each tool call's `.id`/`.function.name`/`.function.arguments`) â€” not `unittest.mock.Mock`, so a wrongly-shaped fake fails loudly with `AttributeError` instead of `Mock` silently auto-creating any attribute.
  - `isolated_db` (autouse) â€” points a fresh `Settings(db_path=...)` at a `tmp_path` file and calls `memory.init_db()` against it. The real subtlety: `memory.py` and `agent.py` both do `from config import get_settings` (a name-rebind into their own module namespace), so patching `config.get_settings` alone does nothing for either â€” the fixture monkeypatches `get_settings` in `config`, `memory`, and `agent` separately. The real `backend/jarvis.db` is never opened by the suite under any circumstance â€” verified directly (see below).
  - `clear_pending` (autouse) â€” resets `agent._PENDING` (module-level mutable dict) before and after every test, since it's mutated by `_process_tool_calls`/`resolve_approval` and could otherwise leak state across tests.
- Five test files: `test_memory.py` (every public `memory.py` function â€” round-trips, upserts, session-scoping, the reminder due/redelivery guard), `test_agent_chat.py` (happy path, a non-gated tool round-trip, round-exhaustion fail-clean), `test_agent_approval.py` (pause+approve+resume, pause+deny, unknown-approval-id), `test_agent_summarize.py` (codifies the exact Phase 7 throwaway-script scenario permanently: doesn't trigger below threshold, triggers at threshold, doesn't double-summarize on a repeat call with no new aged-out messages), `test_main.py` (`/health` needs no auth, `/chat` rejects missing/invalid tokens, a valid token reaches `agent.chat` â€” with `agent.chat` itself monkeypatched so this test never touches the LLM).
- `pytest.ini`: `asyncio_mode = auto` (every test/fixture is async-first, so no `@pytest.mark.asyncio` needed anywhere) + `testpaths = tests`.
- `requirements.txt` gained a `# Phase 14` section: `pytest`, `pytest-asyncio`, `httpx` (the last already an installed transitive FastAPI dependency, but declared directly since `TestClient` needs it).

**Verified caveat, not a bug:** `test_main.py`'s auth tests work correctly, but not for the obvious reason â€” `auth.py`'s `get_current_user` dependency (`Depends(get_settings)`) captured the real, unpatched `config.get_settings` function object at module-import time, before `isolated_db` ever runs, so patching the `get_settings` name doesn't change what that already-bound dependency calls. Token creation (via the patched `get_settings()` in the test body) and the dependency's verification (via the real, unpatched one) still agree, because both ultimately load the same real `.env`'s `JWT_SECRET`/`JWT_ALGORITHM` â€” incidental, not designed. Flagged with a comment directly in `test_main.py` for future-you.

**Verified directly:**
1. `pytest` run from `backend/`: all 24 tests pass (first run ~38s â€” cold import of the heavy ML libs `voice.py` pulls in transitively; second run ~4s).
2. Ran twice in a row â€” identical 24/24 pass both times.
3. Checked `backend/jarvis.db`'s real row counts (facts/conversations/reminders) before and after running the suite â€” unchanged, confirming the real database is never touched.
4. Deliberately broke `_SUMMARIZE_TRIGGER` (10 â†’ 999) to confirm the suite actually catches a real regression â€” the two summarization-threshold tests failed as expected with a clear assertion (`assert 0 == 1`, no completion call happened when one should have). Reverted immediately after confirming (`git diff` showed no residual change).

**How to run:** `cd backend && pytest` before committing any change to `agent.py`, `memory.py`, or `main.py` â€” no CI runs this automatically (explicit decision), so it's a manual pre-commit habit, not an enforced gate.

---

## Phase 16 â€” Vision / Multimodal Input

**Problem solved:** Jarvis was text/voice-only â€” no way to show it an image (a screenshot of an error, a photo, a document) and ask about it.

**Decision made (the open question this phase started with â€” model choice):** local Ollama vision model, `llava`, via a new `ollama_vision_model` setting in `config.py` â€” not routing to `claude`/`openai`, to stay consistent with the project's open-source-only preference. `agent._resolve_model(settings, has_image=...)` picks `ollama_vision_model` instead of the normal `ollama_model` whenever an image is in play, for either of the two pieces below.

**Built both staged pieces from the original plan, not just 16a:**
- **16a â€” image upload.** New `POST /chat/image` (multipart: `image` file + `message`/`session_id` form fields) in `main.py`, reading and base64-encoding the upload, then calling `agent.chat(message, session_id, image_b64=...)`. `agent.chat`'s `messages` list builds a multimodal user-content block (`{"type": "text", ...}` + `{"type": "image_url", ...}`) when an image is present.
- **16b â€” `screenshot` tool.** New `tools/computer.py` function using `mss` to grab the primary monitor (`sct.monitors[1]`, not `[0]` which is the "all monitors" bbox) and return base64 PNG. Approval-gated like Phase 3's other execute/mutate tools (`_APPROVAL_REQUIRED` in `agent.py` now includes `"screenshot"`) â€” reading the desktop is exactly the kind of potentially-sensitive action the Phase 3 approval-gating model exists for. `agent._append_tool_result` special-cases `name == "screenshot"`: instead of injecting the base64 string as literal tool-result text, it builds the same `image_url` content block 16a uses, and switches the in-flight `kwargs["model"]` to the vision model for that round.

**Real bug found and fixed during live testing (two-layer root cause):**
1. The first fix attempt â€” dropping the API-level `tools`/`tool_choice` kwargs entirely on image-attached turns â€” wasn't sufficient on its own. Live-tested against the real backend, the model kept emitting tool-call-shaped JSON as plain text (e.g. `{"type": "function", "function": {"name": "screenshot", ...}}`) instead of ever describing the image. Root cause: `_BASE_SYSTEM_PROMPT`'s plain-text tool-usage instructions ("Use screenshot to...", "call save_fact...") were still being sent every turn regardless of whether the `tools` API param was present, and that prose alone was enough to prime llava into echoing tool-call-shaped output. Fixed by splitting those instructions out into a new `_TOOL_INSTRUCTIONS` constant, only appended in `_build_system_prompt` when `include_tools=True` â€” `chat()` now passes `include_tools=image_b64 is None`. Same reasoning Phase 7's `_maybe_summarize` already applies to its own no-tools completion call, just not previously extended to the image path.
2. Even after that fix, a second, unrelated confound kept producing the same symptom: earlier broken test rounds (before fix #1 landed) had caused the model to hallucinate several `save_fact` calls with junk content (`greeting: hello`, `user_id: 123456`, `user_favorite_color: blue`, etc.) into the real `facts` table. Since facts are loaded into *every* system prompt regardless of session (`_build_system_prompt` â†’ `memory.get_facts()`), this junk kept confusing the model on every subsequent test, including brand-new sessions, even after fix #1 was verified correct in isolation (confirmed by monkeypatching `memory.get_facts` to return `{}` in a standalone script â€” the model immediately gave a correct, in-character image description). Fixed by clearing the polluted facts directly in the database (a data cleanup, not a code change) â€” confirmed with the user first since it mutates persistent memory, who chose to wipe the table entirely rather than keep any of it.

**Verified live**, end to end, against the real running backend with `llava` on CPU (~2-4 min per round-trip, expected for CPU-only vision inference): with a clean session and clean facts, a `POST /chat/image` call returned an actual content-aware description of the attached image (a real screenshot of a terminal/code session) instead of a hallucinated tool call, with `tools_used: []` confirming no tool was invoked. Description *accuracy* itself is mediocre â€” llava misread some specifics (called it a Python/`requests` script with an email client visible, when it was actually a Claude Code terminal diff) â€” that's local-model vision quality, not a bug in the integration.

**Known related risk, not reproduced or fixed:** the screenshot path (16b) drops `tools` from the API call for the round that actually sees the captured image (same mechanism as 16a), but the system message already present in that conversation's history from round 1 â€” built when tools were legitimately available, since the model needs them to decide to call `screenshot` in the first place â€” still carries the full `_TOOL_INSTRUCTIONS` text verbatim. The same hallucination class from bug #1 above could theoretically resurface there, since dropping the kwarg doesn't retroactively edit history. Flagged for awareness; not exercised by the live test above (which only covered 16a).

**Tests:** `backend/tests/test_agent_chat.py` extended to assert `tools`/`tool_choice` are absent from the litellm call on image-attached turns. New `backend/tests/test_agent_screenshot.py` covers the screenshot flow: model switches to the vision model for the image round, `tools`/`tool_choice` dropped for that round, and a denial doesn't inject an image message. All 27 backend tests pass.

**New dependency:** `mss` (screenshot capture) and `Pillow` (litellm's Ollama image-conversion path needs it) added to `requirements.txt`.

---

## Phase 15 â€” Calendar Integration (Self-Hosted CalDAV)

**Problem solved:** Jarvis had agentic email but no calendar â€” no way to check upcoming events, schedule one, or cancel one.

**Decision made (redirected from original plan):** instead of Jarvis acting as a CalDAV *client* against an external account (Google/iCloud, same OAuth/app-password ceremony as Phase 2 but for calendar), Jarvis *hosts* its own calendar via **Radicale** â€” a mature, lightweight, Python-native, open-source CalDAV server (`pip install radicale`). This is consistent with the "fully open source, no accounts" preference even more strictly than the original draft. The calendar is a real CalDAV endpoint, subscribable from any local app (Windows Calendar, Thunderbird, Outlook) at `http://localhost:5232` with the `jarvis`/`CALENDAR_PASSWORD` credential â€” no external service, no OAuth.

**Auth:** Radicale's `htpasswd` auth type (HTTP Basic, the only thing CalDAV clients speak), single username `jarvis`. `CALENDAR_PASSWORD` in `.env` (same convention as `GMAIL_APP_PASSWORD`). `lifespan()` generates `backend/calendar_data/htpasswd` automatically via `passlib.apache.HtpasswdFile` if it doesn't exist â€” no manual setup step.

**Implementation:**
- `backend/radicale.conf` (checked in, not gitignored) â€” binds to `127.0.0.1:5232`, `multifilesystem` storage at `backend/calendar_data/collections/`, `htpasswd` auth pointing at `backend/calendar_data/htpasswd`. Absolute paths hardcoded (same single-machine convention as `config.py`/`voice.py`'s frozen-path fallbacks).
- `backend/tools/calendar.py` â€” `_get_calendar()` (`@lru_cache`, same pattern as `_whisper()`/`_piper()`) connects via `caldav.DAVClient`. `create_event` builds a VEVENT via `icalendar` and saves it; `list_events(days_ahead=7)` calls `date_search` and formats title/start/end/UID; `cancel_event(event_id)` calls `event_by_uid(uid).delete()`. All three have async wrappers via `asyncio.to_thread`.
- `backend/main.py` `lifespan()` â€” after `memory.init_db()`: generates htpasswd if missing, spawns `python -m radicale --config radicale.conf` (stored on `app.state.radicale`), polls `http://127.0.0.1:5232/` until a response (same "wait for readiness" pattern as `desktop/main.js waitForBackend`), then ensures the "Jarvis" calendar collection exists via `principal.make_calendar(name="Jarvis", cal_id="jarvis")` (idempotent). After `yield`, terminates the subprocess. Entire block skipped if `CALENDAR_PASSWORD` is empty â€” backend still starts fine without a calendar configured.
- `backend/tools/__init__.py` â€” `create_event`, `list_events`, `cancel_event` added to `TOOLS`.
- `backend/agent.py` â€” 3 new schemas in `_TOOLS`, one sentence added to `_TOOL_INSTRUCTIONS`. Not in `_APPROVAL_REQUIRED` (personal scheduling data, same tier as Phase 9's reminder tools).
- `backend/requirements.txt` â€” `radicale>=3.3.0`, `caldav>=1.3.0`, `icalendar>=6.0.0`.
- `backend/calendar_data/` added to `.gitignore` (storage + generated htpasswd).

**Subscribe URL for local calendar apps:** `http://localhost:5232/jarvis/jarvis/` â€” username `jarvis`, password = whatever you set in `CALENDAR_PASSWORD`.

**No new test file** â€” subprocess/network integrations are explicitly out of automated pytest scope (same decision as Phase 14 made for `web_search`, email tools, and Phase 17's `read_page`). All existing backend tests unaffected.

**Verification results:**
1. Backend starts cleanly â€” Radicale subprocess starts, `calendar_data/htpasswd` auto-generated (`jarvis:$apr1$...` MD5-APR1 format), "Jarvis" collection created, backend health confirmed. **One real gotcha discovered**: `radicale.conf` was initially written with `htpasswd_encryption = bcrypt`, but `passlib.apache.HtpasswdFile` generates MD5-APR1 (`$apr1$`) hashes by default, not bcrypt â€” so Radicale's bcrypt verifier rejected the MD5 hash with a 401. Fixed by changing `radicale.conf` to `htpasswd_encryption = md5`. Also: `Stop-Process -Force` on Windows kills uvicorn but not its spawned Radicale subprocess â€” the orphaned process held port 5232 with the old config until all Python processes were killed. Both issues are resolved; `radicale.conf` (checked in) now correctly specifies `md5`.
2. Direct tool round-trip verified: `create_event("Phase 15 smoke test", ...)` returned a UID, `list_events(7)` listed it with correct title/time, `cancel_event(uid)` deleted it, `list_events(7)` returned "No upcoming events." â€” confirmed.
3. Wrong-password request to `http://127.0.0.1:5232/jarvis/` returned HTTP 401 â€” confirmed.
4. Live end-to-end through chat: skipped â€” direct test above is the real correctness bar, and the Known Issue (`llama3.1:8b` unreliable tool calling) would obscure results anyway.
5. Subscribe from a local calendar app: not tested â€” steps 2â€“3 confirm the CalDAV server and tools work correctly; subscription URL is `http://localhost:5232/jarvis/jarvis/`, username `jarvis`, password = `CALENDAR_PASSWORD` from `.env`.

---

## Phase 17 â€” Browser-Level Tool (Fetch + Read a Specific Page)

**Problem solved:** Phase 1d's `web_search` only returns search-result snippets (via `ddgs`) â€” no way for Jarvis to open a specific URL and read the actual page content.

**Decision made (the open question this phase started with â€” risk tier):** ungated, like `web_search`/`list_inbox` â€” read-only, no more capable than `web_search` already is, just deeper into one page. Confirmed explicitly with the user before building, since it's a genuinely new agent-initiated network surface (model picks the URL).

**Implementation:** new `backend/tools/browser.py`, `read_page(url)` â€” `requests.get` (10s timeout, explicit `User-Agent` header since some sites block the default `python-requests` UA) + `BeautifulSoup` to strip `<script>`/`<style>` and extract readable text, truncated at 8000 chars (same convention as `computer.py`'s `read_file`). Registered in `tools/__init__.py`'s `TOOLS` dict and `agent.py`'s `_TOOLS`/`_TOOL_INSTRUCTIONS`, **not** added to `_APPROVAL_REQUIRED` per the ungated decision. `requests` + `beautifulsoup4` added to `requirements.txt`.

**Safety addition beyond the original draft plan:** since this tool is ungated (no human-in-the-loop check at all) and the URL is model-chosen, `_is_safe_url` in `browser.py` requires `http`/`https` and resolves the hostname via `socket.gethostbyname`, refusing loopback/private/link-local targets (e.g. `localhost`, `127.0.0.1`) before ever fetching. This is a boundary check on a new external input source â€” the same category as the project's existing input validation, just applied to a network target instead of a file path or shell string â€” not speculative hardening.

**Tests:** per the established Phase 14 convention, network-touching tools (`web_search`, the email tools, and now this one) are explicitly out of scope for the automated pytest suite â€” `web_search` itself has no dedicated test, and the agent-level tool-dispatch mechanism is already covered generically. No new test file added; all 27 existing backend tests still pass.

**Verified directly** (bypassing the LLM, the project's standard "direct tool testing" convention): a real call to `read_page("https://example.com")` returned the actual page text; `read_page("http://localhost:8000/health")` was correctly refused by `_is_safe_url` rather than fetched.

**Live end-to-end through chat reproduced the pre-existing Known Issue instead of confirming reliable tool selection.** Asked Jarvis twice to read `https://example.com` â€” once plainly, once explicitly naming `read_page` â€” and both times the model called `web_search` three times instead, exhausted the round budget, and fell through to the standard clean-failure message. This is the same `llama3.1:8b` tool-call-judgment unreliability documented in the Known Issue section above (now choosing among more tools than ever), not a defect introduced by this phase â€” the tool itself is confirmed working via the direct test above. Re-verify this specific case if a stronger model is ever swapped in.

---

## Phases 26–29 — Improvement Sprint (2026-07-05)

**Triggered by:** a systematic codebase analysis run on 2026-07-05 that surfaced nine discrete improvements. Full plan with complete code for every task: `docs/superpowers/plans/2026-07-05-improvements.md`.

**Nine improvements identified:**

1. **`_MAX_ROUNDS=3` too low for browser automation** (Phase 26.1 — Bug): `browser_navigate` → `browser_fill` → `browser_submit` = 3 rounds, leaving no room for a final text response. After `resolve_approval` re-enters `_run_rounds`, `rounds_done` is already 3, so `while state.rounds_done < 3` is immediately false — the loop never runs and the request falls through to the "I wasn't able to complete that" message even though all tools succeeded. Fixed: `_MAX_ROUNDS = 6` constant, `while state.rounds_done < _MAX_ROUNDS`.
2. **`ollama_model` default mismatch** (Phase 26.2 — Minor): `config.py` defaults to `"llama3.1"` but the installed model tag is `"llama3.1:8b"`. LiteLLM resolves the tag anyway — masked, not broken, but misleading.
3. **`refresh_token_expire_days` dead config** (Phase 26.3 — Maintainability): declared in `config.py` and `.env.sample` but no refresh endpoint exists, so the setting does nothing.
4. **`pyinstaller` in runtime requirements** (Phase 26.4 — Maintainability): `requirements.txt` is the runtime dep set, yet it includes a 100 MB build-only tool. Split: move `pyinstaller>=6.21.0` to a new `requirements-build.txt`.
5. **`OLLAMA_VISION_MODEL` missing from `.env.sample`** (Phase 26.5 — Minor): `config.py` has the `ollama_vision_model` setting but `.env.sample` has no corresponding entry — invisible to a new setup.
6. **Wake-word constants buried in code** (Phase 26.6 — Maintainability): `WAKEWORD_THRESHOLD = 0.6`, `_SILENCE_RMS_THRESHOLD`, `_SILENCE_FRAMES_TO_STOP`, `_MAX_COMMAND_FRAMES` are hardcoded in `voice.py`/`main.py`. Phase 10's HANDOFF section says "expect to need tuning" — but there's no env-var path to tune from.
7. **`delete_task` missing** (Phase 27.1 — Feature gap): tasks can be completed but never permanently removed. `memory.py` has no `delete_task`; the agent has no corresponding tool.
8. **`export_memory_md` on the hot path** (Phase 28.1 — Performance): called inside `_build_system_prompt`, which runs on every chat turn, writing a markdown file to disk (via `asyncio.to_thread`) even when memory hasn't changed since the last turn.
9. **No LLM streaming** (Phase 29 — Feature): `/chat` buffers the full reply before returning; the frontend shows nothing until the complete response arrives. Token-by-token streaming over SSE would eliminate the blank-screen wait.

**Status as of 2026-07-06:**

| Task | Description | Status | Commit |
|---|---|---|---|
| 26.1 | `_MAX_ROUNDS = 6` fix + 2 new tests | **Done** | `0ad72df` |
| 26.2 | Fix `ollama_model` default to `"llama3.1:8b"` | **Done** | `55cb9d2` |
| 26.3 | Remove dead `refresh_token_expire_days` from config + `.env.sample` | **Done** | `8ec8ffa` |
| 26.4 | Split pyinstaller to `requirements-build.txt` | **Done** | `22e7b5f` |
| 26.5 | Add `OLLAMA_VISION_MODEL` to `.env.sample` | **Done** | `a1d8018` |
| 26.6 | Move wake word tuning constants to `config.py` + `.env.sample` | **Done** | `69da4ff` |
| 27.1 | Add `delete_task` to `memory.py`, `agent.py`, and tests | **Done** | `9d13168` |
| 28.1 | Debounce `export_memory_md` — remove from `_build_system_prompt`, trigger on mutation | **Done** | `72aee67` |
| 29.1 | Add `sse-starlette>=1.6.5` to `requirements.txt` | **Done** | `85fd7c4` |
| 29.2 | Add `_stream_rounds` generator + `stream_chat` entry point to `agent.py` | **Done** | `aa129e8` |
| 29.3 | Add `POST /chat/stream` SSE endpoint to `main.py` | **Done** | `234bb9d` |
| 29.4 | Add `streamMessage()` async generator + streaming UI to frontend | **Done** | `3f0cc0f` |

**Note:** Tasks 29.2–29.4 are sequentially dependent (backend streaming must exist before the frontend consumer). All other tasks are independent.

**Pre-existing staged changes (commit separately):** `CLAUDE.md` and `frontend/tsconfig.json` were already staged before this improvement sprint. They need their own commit, separate from any improvement task commits.

---

## Phases 30–34 — Planned Features

Five independently shippable features identified on 2026-07-06. Each follows the established pattern: new tool file in `backend/tools/`, registered in `tools/__init__.py`, dispatched in `agent.py`'s `_run_tool`, schema added to `_TOOLS`, sentence added to `_TOOL_INSTRUCTIONS`. None require frontend changes unless otherwise noted.

---

### Phase 30 — Weather

**Status: Done (2026-07-06).** `backend/tools/weather.py` implemented as designed below (plus a `DEFAULT_LOCATION` config fallback). Verified directly against the live Open-Meteo API: now/today/tomorrow/this-week formats, unknown-location and no-location cases all correct. 44/44 tests pass. Note: the backend venv was missing several phases' deps (caldav, kokoro-onnx, pypdf, playwright, sse-starlette) — reinstalled during this phase.

**Goal:** `get_weather(location, when)` returns current conditions and a short forecast as plain text Jarvis can include in replies or a scheduled briefing.

**Approach:** Open-Meteo (`https://api.open-meteo.com/v1/forecast`) — free, no API key, no account. Two-step fetch: geocode the location string via Open-Meteo's geocoding API (`https://geocoding-api.open-meteo.com/v1/search`), then fetch forecast for the resulting lat/lng. Return a short human-readable summary (temperature, condition, high/low) rather than raw JSON.

**Files:**
- Create `backend/tools/weather.py` — `get_weather(location: str, when: str = "now") -> str`. `when` accepts `"now"`, `"today"`, `"tomorrow"`, `"this week"`. Uses `requests` (already in requirements from Phase 17).
- Register in `backend/tools/__init__.py`
- Dispatch + schema + instruction in `backend/agent.py`

**Config:** No new settings required — Open-Meteo is keyless. Optionally add `DEFAULT_LOCATION` to `config.py` + `.env.sample` so Jarvis can answer "what's the weather?" without always asking for a location.

**Gating:** Not approval-gated (read-only, same tier as `web_search`).

**Tests:** Live network calls are out of scope per Phase 14 convention (same as `web_search`). No new test file needed.

---

### Phase 31 — Spotify Control

**Status: Code done (2026-07-06), awaiting credentials.** Implemented as designed: 5 tools in `tools/spotify.py` (module-level access-token cache refreshed from the long-lived refresh token; friendly errors for NO_ACTIVE_DEVICE and Premium-required), `tools/spotify_auth.py` one-time OAuth helper, config keys in `config.py`/`.env.sample`. Registration follows the Gmail pattern (always registered, config checked lazily at call time — all 5 return a setup message when unconfigured, verified directly). **Live playback untested** until the user creates the Spotify app and runs the auth helper — see `.env.sample` for the 3 setup steps. 45/45 tests pass.

**Goal:** Control the Spotify desktop app — play, pause, skip, set volume, report what's playing — so Jarvis can manage music on request.

**Approach:** Spotify Web API with OAuth2. Requires a one-time free app registration at developer.spotify.com to get a `client_id` + `client_secret`, and an initial browser OAuth flow to get a refresh token. After that, token refresh is automatic. Use `spotipy` rather than raw httpx to avoid reimplementing OAuth.

**Files:**
- Create `backend/tools/spotify.py` — `spotify_play(query)`, `spotify_pause()`, `spotify_next()`, `spotify_volume(level: int)`, `spotify_now_playing() -> str`. Auth via stored refresh token + `spotipy.oauth2.SpotifyOAuth` for auto-refresh.
- Add to `backend/requirements.txt`: `spotipy>=2.24.0`
- Add to `backend/config.py` + `.env.sample`: `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_REFRESH_TOKEN`
- Register in `backend/tools/__init__.py` — skip registration if `SPOTIFY_CLIENT_ID` is empty (same pattern as Gmail)
- Dispatch + schema + instruction in `backend/agent.py`

**One-time setup:** A small helper script `backend/tools/spotify_auth.py` opens the browser OAuth flow and prints the refresh token to paste into `.env`. No re-auth after that.

**Gating:** Not approval-gated — play/pause/skip are harmless and an approval prompt would kill the UX for music control.

---

### Phase 32 — GitHub Integration

**Status: Done (2026-07-06).** 4 tools in `tools/github.py` via async httpx (httpx promoted from test-only to runtime dep). Gmail-style lazy config (`GITHUB_TOKEN`/`GITHUB_DEFAULT_REPO`); `github_create_issue` approval-gated. Verified live against the real `Kaazmo7/jarvis` repo using the local `gh` CLI token in a throwaway script (list_prs/list_issues returned real authenticated responses; nonexistent repo degraded to a graceful error string) — chat usage still needs `GITHUB_TOKEN` set in `.env`. 45/45 tests pass.

**Goal:** Jarvis can answer questions about your GitHub repos — open PRs, recent issues, PR review status — and optionally create issues on request.

**Approach:** GitHub REST API via `httpx` (already in requirements as a test dep) with a personal access token (PAT). No OAuth needed for a single-user tool. PAT scoped to `repo` read + `issues` write.

**Tools:** `github_list_prs(repo)`, `github_get_pr(repo, number)`, `github_list_issues(repo, state)`, `github_create_issue(repo, title, body)`. `repo` is `owner/name` format; `GITHUB_DEFAULT_REPO` config lets the user omit it for their primary repo.

**Files:**
- Create `backend/tools/github.py`
- Add to `backend/config.py` + `.env.sample`: `GITHUB_TOKEN`, `GITHUB_DEFAULT_REPO`
- Register in `backend/tools/__init__.py` — skip if `GITHUB_TOKEN` is empty
- Dispatch + schema + instruction in `backend/agent.py`

**Gating:** Read operations (`list_prs`, `get_pr`, `list_issues`) are not gated. `create_issue` is approval-gated — it writes to a shared repo visible to others.

---

### Phase 33 — System Monitoring

**Status: Done (2026-07-06).** Implemented as designed: `tools/system_monitor.py` (`get_stats` primes per-process CPU counters before sampling — the first `cpu_percent()` per process always reads 0.0), inline `get_system_stats`/`watch_system`/`clear_system_watch` in `agent.py` mirroring the screen-watch trio, `_system_monitor_loop` started/cancelled in `lifespan()` alongside the screen monitor. Minimum interval is 60s (text-only LLM check — cheaper than Phase 22's vision floor of 300s). Verified directly; 45/45 tests pass.

**Goal:** Jarvis can report current CPU/RAM/disk usage and top processes on demand, and set a condition-based watch that alerts when a threshold is crossed (e.g. "tell me when the build finishes" = CPU drops below 20%).

**Approach:** `psutil` for stats. Watch loop follows the same pattern as Phase 22's `watch_screen`: a module-level `_SYSTEM_WATCH` dict, a background `asyncio` task on a configurable interval that checks the condition and fires a notification when triggered. Condition is a natural-language string the LLM evaluates against the current stats snapshot — same pattern as `watch_screen`'s `condition` parameter.

**Tools:** `get_system_stats() -> str` (formatted CPU/RAM/disk/top-processes snapshot), `watch_system(condition: str, interval_seconds: int)`, `clear_system_watch()`.

**Files:**
- Create `backend/tools/system_monitor.py` — `get_stats() -> str` using `psutil`
- Add to `backend/requirements.txt`: `psutil>=6.0.0`
- Inline dispatch + schema + instruction in `backend/agent.py` (same as `watch_screen`/`clear_screen_watch` — no separate tool file registration needed for the watch state)

**Gating:** `get_system_stats` and `clear_system_watch` are not gated. `watch_system` is approval-gated (starts a persistent background loop).

**Tests:** Add `test_get_system_stats_inline_tool` to `backend/tests/test_agent_chat.py`. `psutil` calls are real and fast; no mock needed.

---

### Phase 34 — Scheduled Briefings

**Status: Done (2026-07-06).** As designed, with one deliberate deviation: **no `BRIEFING_TIMEZONE` setting** — every other time feature (reminders, watches) uses local `datetime.now()` on this single-machine app, so briefings do too (`BRIEFING_TIME` is local HH:MM). `_briefing_loop()` in `main.py` ticks every 60s and fires on the first tick on-or-after `BRIEFING_TIME` per day — including catch-up when the backend starts later in the day (the tray app autostarts at login, usually after 08:00). Generation goes through the normal `agent.chat()` on the `main` session; any approval-gated tool call is auto-denied via `resolve_approval(..., False)` so the background task never blocks. Result stored in the new `briefings` table, delivered by frontend polling of `GET /briefings/due` (same 30s `useEffect` as reminders, rendered as a Jarvis bubble + notification). Off by default (`BRIEFING_ENABLED=false`). 49/49 tests pass; tsc clean. Live generation quality depends on the local model's tool-calling (see Known Issue).

**Goal:** Jarvis delivers a proactive daily summary at a configured time — calendar events for the day, pending tasks, unread email count, and weather — without the user having to ask.

**Approach:** A background `asyncio` task in `main.py`'s `lifespan()` checks the configured briefing time once per minute. When it fires, it calls `agent.chat()` with a fixed briefing prompt ("Generate a morning briefing. Include: today's calendar events, pending tasks, unread email count, and current weather for [location].") and stores the result in a new `briefings` SQLite table. The frontend polls `GET /briefings/due` on the same 30s interval as reminders and surfaces the result as a Jarvis chat bubble + Web Notification. Marks delivered on read, same as reminders.

**Config:** Add to `backend/config.py` + `.env.sample`: `BRIEFING_ENABLED=false`, `BRIEFING_TIME=08:00` (24h local time), `BRIEFING_TIMEZONE=America/New_York`.

**Files:**
- Add `briefings` table + `create_briefing(content)` + `get_due_briefings() -> list` to `backend/memory.py`
- Add `GET /briefings/due` endpoint to `backend/main.py`
- Add briefing scheduler `asyncio.create_task` to `lifespan()` in `main.py` — only if `BRIEFING_ENABLED`
- Frontend `frontend/app/page.tsx`: poll `/briefings/due` in the existing reminder `useEffect`, render as a Jarvis chat bubble

**Prerequisite:** Phase 30 (weather) should land first so the briefing includes weather. Phases 15 (calendar), 18 (tasks), and 2 (email) are already done.

**Gating:** The briefing generation call runs with tools enabled so it can call `list_events`, `list_tasks`, `list_inbox`, `get_weather`. Any approval-gated tool that fires during a briefing is skipped gracefully — background tasks can't block waiting for user input.

---

## Phases 35–40 — Planned Features (continued)

---

### Phase 35 — Conditional Reminders

**Status: Done (2026-07-06).** `condition` column added to `reminders` (with an idempotent `PRAGMA table_info` + `ALTER TABLE` migration in `init_db`, verified against a copy of the real DB). Conditional reminders flow through new `get_due_conditional_reminders`/`mark_reminder_delivered`/`requeue_reminder` — the `/reminders/due` endpoint evaluates each due condition via `agent.evaluate_condition()` (a small standalone tool loop offering only ungated tools, so it can call `get_weather`/`get_system_stats` but can never block on approval; returns False if no verdict within 3 rounds) and either delivers or requeues **+300s** (`_CONDITION_RECHECK_SECONDS` — re-evaluating on every 30s frontend poll would hammer the local model). **Known behavior, per design:** a never-true condition requeues indefinitely; the user cancels it via `cancel_reminder` if it goes stale. 48/48 tests pass (3 new).

**Goal:** Reminders that fire based on a condition rather than (or in addition to) a fixed time. "Remind me to take an umbrella if it's going to rain tomorrow morning" — checks weather at the scheduled time and only notifies if the condition holds.

**Approach:** Extend the existing `reminders` table with an optional `condition` text column. The reminder poller in `main.py` evaluates any condition by running a quick `agent.chat()` call with a yes/no prompt ("Given the current context, is this condition true: [condition]? Answer only yes or no.") before marking it delivered. If the condition is false the reminder is re-queued for the next poll interval. Condition evaluation uses no approval-gated tools.

**Files:**
- `backend/memory.py` — add `condition` column to `reminders` schema; update `create_reminder`, `get_due_reminders`; add `requeue_reminder(id, next_check_at)`
- `backend/main.py` — update the reminder polling loop to evaluate conditions before delivering
- `backend/agent.py` — update `create_reminder` tool schema + instruction to accept optional `condition` param

**Prerequisite:** Phase 30 (weather) unlocks weather-based conditions. Phase 33 (system monitoring) unlocks resource-based conditions. Works without either — just fewer useful condition types.

---

### Phase 36 — Clipboard Integration

**Status: Done (2026-07-06).** Implemented as designed. `get_clipboard` truncates at 8000 chars (same convention as `read_file`); `set_clipboard` is approval-gated and its approval prompt shows an 80-char preview of the text. Verified directly (write → read-back → empty case, original clipboard restored); 45/45 tests pass.

**Goal:** Jarvis can read the current clipboard and act on it — summarize, translate, reformat — without the user having to paste manually. Can also write back to clipboard.

**Approach:** `pyperclip` for cross-platform clipboard read/write.

**Tools:** `get_clipboard() -> str`, `set_clipboard(text: str)`.

**Files:**
- Create `backend/tools/clipboard.py`
- Add to `backend/requirements.txt`: `pyperclip>=1.9.0`
- Register in `backend/tools/__init__.py`
- Dispatch + schema + instruction in `backend/agent.py`

**Gating:** `get_clipboard` is not gated (read-only). `set_clipboard` is approval-gated — it silently overwrites whatever is on the clipboard.

---

### Phase 37 — Finance Tracking

**Status: Done (2026-07-07).** Implemented as designed, with two decisions confirmed with the user: **heuristic CSV column auto-detect** (common header names; single signed Amount column or Debit/Credit pair; `$`/comma/parentheses amount cleanup; unmappable headers raise a ValueError naming them; junk rows like summary footers are skipped) and a **fixed category list** (`CATEGORIES` in `tools/finance.py` — food, groceries, transport, shopping, utilities, entertainment, health, subscriptions, income, other). All three tools dispatch inline in `_run_tool` (the memory-backed tier — `import_transactions` also needs `agent.py`'s LLM plumbing for categorization, which `tools/` can't import without a cycle; `tools/finance.py` is pure CSV parsing). Categorization is batched no-tools completions (`_categorize_transactions`, ≤40 descriptions/call, demands a JSON array, tolerates code fences, falls back to `other` on unparseable output); positive amounts are auto-tagged `income` with no LLM call. Re-imports dedupe on exact `(date, description, amount)`. Verified directly against real qwen3:8b: all 8 sample transactions categorized correctly on the first pass, per-category summary and dedupe correct. 83/83 tests pass (11 new in `tests/test_finance.py`).

**Goal:** Jarvis can answer spending questions ("how much did I spend on food this month?") from imported bank/card transaction data.

**Approach:** File-import based — no bank credentials or OAuth. User exports a CSV from their bank; Jarvis imports it via `import_transactions(file_path)`. Transactions stored in SQLite. Categorization is LLM-driven on import — model assigns each transaction to a category (food, transport, utilities, etc.) from the description. Query tools answer spending questions directly from the DB.

**Tools:** `import_transactions(file_path)` (approval-gated), `get_spending_summary(period, category)`, `list_transactions(period, category, limit)`.

**Files:**
- Create `backend/tools/finance.py`
- `backend/memory.py` — add `transactions` table + CRUD functions
- Register + dispatch + schema + instruction in `backend/agent.py`

**Gating:** `import_transactions` is approval-gated. Query tools are not.

---

### Phase 38 — Messaging Platforms

**Status: Discord done (2026-07-07), send-only.** Confirmed with the user: Discord first, send-only (receiving needs a persistent gateway listener — deferred until wanted). **Deliberate deviation from the sketch below:** plain REST via `httpx` (`POST /api/v10/channels/{id}/messages`, `Authorization: Bot <token>`), not `discord.py` — send-only is one POST, and `discord.py` is a gateway client built around a persistent websocket, pointless weight here; no new dependency either. `tools/discord.py` mirrors `tools/github.py` exactly (always registered, lazy config check, friendly errors); rejects >2000-char messages (Discord's hard limit) rather than silently truncating approved content. `discord_send` is approval-gated and the approval prompt shows the **full message text** (run_code precedent — the content is what's being approved). Config: `DISCORD_BOT_TOKEN` (secret) + `DISCORD_DEFAULT_CHANNEL_ID`, wired through the Phase 41 conventions (`_FIELDS`, `/setup/status` `discord.configured`, Settings-page section + pill; no wizard step — that's first-run essentials only). Setup steps in `.env.sample`. Verified directly: unconfigured/no-channel/too-long paths all return clean guidance; 84/84 tests pass (1 new). **Live send untested** until the user creates the bot and fills in the token — same status as Spotify's credentials gap.

**Goal:** Jarvis can send messages on at least one modern platform beyond email.

**Approach:** One platform at a time, each opt-in (only registered if configured). Recommended priority:

1. **Discord** — easiest: `discord.py` bot token, no phone number needed, works in DMs or a private server. `discord_send(channel_or_user, message)`.
2. **Slack** — `slack_sdk`, workspace bot token. Useful if you use Slack for work.
3. **SMS** — Twilio API (paid Twilio number required). `sms_send(to, message)`.
4. **WhatsApp** — no official personal API; Meta's Cloud API requires a business account. Consider last.

**Files (per platform):**
- Create `backend/tools/discord.py` (or `slack.py`, `sms.py`)
- Add config to `config.py` + `.env.sample` (bot token / API keys)
- Register conditionally in `backend/tools/__init__.py` (skip if token empty)
- Dispatch + schema + instruction in `backend/agent.py`

**Gating:** All send operations are approval-gated — messages go to real people.

---

### Phase 39 — Image Generation

**Status: Done (2026-07-07), local-only.** User decisions: no DALL-E path (no OpenAI key, conflicts with no-paid-APIs preference); built **GPU-ready** — this machine has no CUDA GPU (Intel Iris Xe), but `tools/image_gen.py` auto-detects (`cuda`+float16 when available, CPU+float32 today), so the same code gets fast when a GPU machine arrives. **PyPI torch is the CPU build — on a CUDA machine reinstall with `pip install torch --index-url https://download.pytorch.org/whl/cu124`** (noted in requirements.txt too). Default model `stabilityai/sd-turbo` (512×512; 1-step/no-CFG heuristic keyed on "turbo" in the name, 25-step/7.5-CFG otherwise) via a new `IMAGE_GEN_MODEL` setting (`_FIELDS` + Settings-page Advanced field), so a GPU machine can swap to sdxl-turbo with no code change. Weights (~2.5GB) auto-download from HF on first use (faster-whisper convention); pipeline cached with `@lru_cache` (voice.py convention).

**Delivery architecture (the original sketch below missed this):** the base64 PNG must never enter the LLM context. `_append_tool_result` special-cases `generate_image` (sibling of the `screenshot` case): a pure-base64 result (no spaces) goes onto a new `images: list[str]` on `_ChatState`/`ChatResult` — threaded exactly like Phase 12's `tools_used`, including the `_stream_rounds` `done` event and `main.py`'s `ChatResponse.images` — while the model's tool-result slot gets "Image generated and shown to the user."; error strings (not-installed guidance, `_run_tool` errors) contain spaces and fall through as normal tool results. Frontend sets the existing `Message.imageUrl` from `data:image/png;base64,…` in both `handleChatResponse` and the stream `done` handler — the chat bubble already rendered `imageUrl`, zero rendering changes. Ungated per the original design. **PyInstaller warning:** torch adds ~1.5GB+ — the deferred Phase 6 desktop rebuild should consider excluding image gen or shipping it as an optional install.

**Verified:** 86/86 tests pass (2 new in `tests/test_agent_image_gen.py` — success threads the image to `ChatResult.images` with only the confirmation string visible to the model; failure passes the error through with `images` empty). Real CPU generation verified directly and visually inspected: a photorealistic "red apple on a wooden table" in **29s on this CPU** with weights cached (~20s of that is one-time-per-process pipeline load), far better than the pre-build 1–3 min estimate. First-ever call also downloads the ~2.5GB weights.

**Goal:** Jarvis can generate images from text prompts and display them inline in the chat.

**Approach:** Two options; implement whichever is available at runtime:
1. **Local — Stable Diffusion via `diffusers`** — fully private, no API key, requires CUDA GPU (~4 GB VRAM). Skip registration if no GPU detected (`torch.cuda.is_available()`).
2. **API — OpenAI DALL-E 3** — fast, ~$0.04/image, uses `OPENAI_API_KEY` already in config.

Tool returns base64 PNG. Frontend needs to render it inline in the chat bubble (new message content type, similar to how image uploads are displayed today).

**Files:**
- Create `backend/tools/image_gen.py` — `generate_image(prompt: str) -> str` (returns base64 PNG)
- Add to `backend/requirements.txt`: `diffusers>=0.30.0`, `torch>=2.0.0` (GPU path — optional/documented)
- Register in `backend/tools/__init__.py` — skip if neither GPU nor `OPENAI_API_KEY`
- Dispatch + schema + instruction in `backend/agent.py`
- Frontend `page.tsx` — detect base64 image in tool result and render `<img>` in the chat bubble

**Gating:** Not approval-gated — image generation is harmless and the UX delay of an approval prompt would be jarring.

---

### Phase 40 — Multi-Step Autonomous Tasks

**Status: Done (2026-07-07).** `run_task(goal)` (approval-gated — it's a broad "go do things" instruction) spawns `_run_autonomous_task` via `asyncio.create_task` (strong refs in `_BACKGROUND_TASKS` so tasks aren't GC'd). The sub-agent loop (`_autonomous_task_loop`): task-scoped message list (never saved to conversation history), `_build_system_prompt("main")` + a be-concise/no-follow-ups block, up to `_TASK_MAX_ROUNDS = 20` rounds, hard `asyncio.wait_for` timeout from the new `TASK_TIMEOUT_SECONDS` setting (default 300, wired through `_FIELDS`/Settings page). Every outcome — report, round exhaustion, timeout, crash — lands as a `task_results` row (mirror of `briefings`), delivered by `GET /task-results/due` in the existing 30s frontend poll as a "Task complete: {goal}" bubble + notification.

**Two deliberate deviations from the sketch below:** (1) no mid-task approval pausing — the sub-agent gets **ungated tools only**, and a gated call the model hallucinates anyway is refused with a tool-result message, never executed (user chose this over the sketched "consolidated approval prompt"; matches Phase 34's background-can't-block precedent). (2) `generate_image` is also excluded — its base64 return would flood the task context and `task_results` delivery is text-only. **Related fix, separate commit:** the same hallucinated-gated-call hole existed in Phase 35's `evaluate_condition` (only ungated tools *offered*, but whatever the model called was executed via `_run_tool`, which doesn't enforce approval) — now guarded identically.

**Verified:** 92/92 tests pass (5 new in `tests/test_agent_autonomous.py` + 1 evaluate_condition guard test — happy path, gated-refusal, gated-not-offered, timeout, delivery). Live against qwen3:8b: the **timeout path verified for real twice** — both runs produced and delivered the "hit its time limit" `task_results` row correctly. The live *happy* path did not complete on this machine: **measured 221s for a single qwen3:8b completion with the 47 offered tool schemas attached (vs 4s with no tools)** — CPU prompt-processing of the schema block dominates, so the sketch's 300s default allowed barely one round. Default raised to `TASK_TIMEOUT_SECONDS=900` (tunable in Settings; on a GPU or API model a round is seconds and this is generous). A final live happy-path run was stopped mid-execution rather than completed — if you want it confirmed, run a simple goal ("save a note titled X…") via chat and wait for the "Task complete" bubble; the loop/guard/delivery plumbing is what the tests already pin down.

**Goal:** "Research X, write a summary, save it as a note, and email it to me" executes as one instruction unattended. Jarvis works through a plan and reports back when done.

**Approach:** A new `run_task(goal: str)` tool launches a sub-agent loop: `_run_rounds` with a higher round limit (e.g. 20) and all non-destructive tools available. The outer `chat()` call returns immediately with a "task started" acknowledgement. The sub-agent runs in a background `asyncio.Task`, writes its final report to a new `task_results` table in SQLite, and the frontend polls for it (same delivery pattern as briefings — Phase 34).

**Design constraints:**
- Sub-agent uses a separate task-scoped history so it doesn't pollute the main conversation log until it's done.
- Hard timeout (configurable, default 5 minutes) to prevent runaway loops.
- Approval-gated tools within the sub-agent pause and surface a single consolidated approval prompt to the user rather than blocking the background task indefinitely.
- Sub-agent system prompt includes: "When all steps are complete, output a concise summary of what you did and the results. Do not ask follow-up questions."

**Files:**
- `backend/agent.py` — add `_run_autonomous_task(goal, session_id)` async function + `run_task` dispatch
- `backend/memory.py` — add `task_results` table (goal, result, delivered flag — same pattern as `briefings`)
- `backend/main.py` — add `GET /task-results/due` endpoint
- Frontend `page.tsx` — poll `/task-results/due` in the existing reminder/briefing `useEffect`

**Gating:** `run_task` itself is approval-gated — it's a broad "go do things" instruction that could trigger many downstream actions.

---

## Phase 41 — Settings Tab + First-Run Onboarding Wizard (2026-07-07)

Every integration is now configurable from the app itself — no hand-editing `.env`, no one-time shell commands. Backend: `backend/envfile.py` (line-surgery `.env` writer) + `backend/setup_api.py` (`/setup` router, mounted in `main.py` next to `auth_router`). Frontend: `/settings` page (linked from the chat header) + `/setup` onboarding wizard (login auto-redirects there while default credentials are active).

Key mechanics, in the order they'll bite you:

- **`envfile.write_env_values()` also syncs `os.environ`.** litellm's import calls `load_dotenv()`, copying the real `.env` into the process env, and pydantic-settings gives real env vars precedence over the file. Without the sync, a PUT + `get_settings.cache_clear()` would keep returning stale startup-time values. Discovered via a failing test, not speculation.
- **`_FIELDS` registry in `setup_api.py`** drives the config allowlist, secret masking (GET returns `••••` + last-4 hint only when ≥ 8 chars stored), and `restart_required` reporting (lifespan-only consumers: calendar, briefings, cors_origins). `jarvis_password`/`jwt_secret` are deliberately absent — only `POST /setup/secure` can touch them, writing both the new password and a fresh `token_hex(32)` JWT secret in one shot; the frontend re-logins silently with the username it now keeps in localStorage.
- **PUT validates before writing**: unknown keys 422, then `Settings.model_validate` on a merged dump so a bad value never lands in `.env`. LLM-field changes re-run `agent.setup_llm()`.
- **Installer jobs** (`_JOBS`/`_TASKS`, in-memory like `agent._PENDING`): `POST /setup/install/{name}` + snapshot polling via `GET /setup/install/status`. Runners: Ollama `/api/pull` streaming (true %), playwright/piper subprocesses (indeterminate, detail = last output line), Kokoro httpx streaming download (byte %, `.part` → `os.replace`), openwakeword via `to_thread`. 409 while running; finished jobs can re-run.
- **Spotify OAuth in-app**: `POST /setup/spotify/connect` runs the proven `tools/spotify_auth.py` flow in a thread (browser opens on the backend machine — run it at the PC), writes the refresh token, clears `tools.spotify._token_cache`. The script survives as a fallback.
- **Frontend race fixed during verification**: initial page-load fetches were gated on one `Promise.all`, so a slow `/setup/status` could land a stale jobs snapshot *after* an Install click and clobber its running state. Loads now set state per-fetch; Install sets the running job optimistically.
- **Tests**: `tests/test_envfile.py` + `tests/test_setup_api.py` (envfile round-trips, masking, 422s, secure, status flips, job lifecycle with monkeypatched runners, Spotify success/400). The test fixture patches `setup_api.get_settings` with an `lru_cache`d fake (so `cache_clear()` works) and strips Settings keys from `os.environ` — same conftest name-rebind gotcha as everywhere else.
- **Side effect**: the Kokoro model files (~340MB) are now actually installed on this machine — the "kokoro: false" gap is gone; TTS uses `bm_george` instead of the Piper fallback.
- **Second side effect**: `llava` is now pulled too — Ollama was down most of the session (status/installer buttons truthfully reflected that), but once started for the final chat regression check, the `ollama_vision_model` install job was run for real and completed. Vision features (Phase 16 screenshot, Phase 22 screen watch) are no longer blocked on a missing model.
- **Not done**: Electron installer rebuild (explicitly deferred — the packaged static export predates both the HUD redesign and this phase; rebuild frontend + `npm run dist` when packaging next).

---

## Bugs Fixed This Session (context for "why does the code look like this")

1. **`CORS_ORIGINS` needed JSON-list format.** `cors_origins: list[str]` in `config.py` is parsed by pydantic-settings as JSON from the env var â€” a bare `http://localhost:3000` crashes on startup. Must be `["http://localhost:3000"]`.
2. **`duckduckgo_search` â†’ `ddgs`.** The package was renamed upstream with a breaking API change (`AsyncDDGS` removed). `search.py` now uses `ddgs.DDGS().text()` wrapped in `asyncio.to_thread` (it's sync, not async).
3. **Agent loop could return an empty reply.** If the model exhausted all 3 tool-call rounds without producing text, `agent.py` returned `""`. Fixed to return a fixed clean-failure message instead of an empty string. (An earlier attempt forced one more completion with `tools` dropped â€” this sometimes caused the model to hallucinate entirely fabricated conversation turns from the tool-call-laden history, so that approach was reverted in favor of just failing clean.)
4. **`.env` was never actually being read.** `config.py` had `env_file=".env"`, resolved relative to the *current working directory*. Since uvicorn is run from `backend/` but `.env` lives in the project root, this never matched â€” `Settings()` silently used class defaults the entire time. Masked because every default happened to coincide with the `.env` value (admin/changeme, and `ollama_model`'s class default `"llama3.1"` mapping to the same Ollama tag as `llama3.1:8b`). Surfaced when `gmail_email`/`gmail_app_password` had no such default. Fixed by resolving the path from `__file__` instead of cwd.
5. **Tool exceptions crashed the whole request.** A malformed tool argument (e.g. model passing a garbage string to `read_email`) raised uncaught, 502ing the entire `/chat` call. `_run_tool` now catches exceptions and returns them as a tool-result string so the loop can continue or fail clean gracefully.
6. **Frontend 404 on `/login`** turned out to be a stale Turbopack `.next` cache, not a code bug â€” `rm -rf .next` and restart fixed it.

---

## Milestone A — Unified /events channel (2026-07-07)

First VISION.md milestone, done. One authenticated `GET /events` WebSocket replaces the three 30s frontend polling loops — `/reminders/due`, `/briefings/due`, `/task-results/due` are **removed**. See the "Unified /events channel" section of `CLAUDE.md` for the architecture (new `backend/events.py` pub/sub, `_events_loop()`/`_push_due_events()` in `main.py`, insert-time `events.notify()` sites, frontend socket with 5s reconnect).

**Real bug found while building — asyncio.Event loop binding.** `events.py`'s module-level wake `asyncio.Event` binds to the first event loop that `wait()`s on it (Python 3.10+ guard). Under pytest, each `TestClient` creates a fresh loop, so the second test touching the app got `RuntimeError` from `_wake.wait()` inside `_events_loop` — caught by the loop's blanket `except Exception`, which retried instantly and **hot-spun a CPU core while silently hanging the test run** (the suite sat frozen at 40/98 dots with 400+ CPU-seconds burned). Two fixes: `events.reset()` (fresh Event + cleared subscribers) is called from `lifespan()` startup so every app instance binds its own loop, and the loop's catch-all now sleeps 5s before retrying so no future exception class can hot-spin it. Remember the pattern: any module-level asyncio primitive needs a lifespan-time reset to survive the test suite.

**Verification:** 98/98 tests pass (6 new in `tests/test_events.py` — auth rejection with close code 1008, backlog flush on connect for all three event types with delivered-once semantics, dead-subscriber cleanup in `publish()`); `npx tsc --noEmit` clean; plus a live end-to-end check against the real running backend — backlog events arriving on connect, a timed-tick reminder arriving while connected, and bad-token rejection.

**Behavior notes:** multiple connected clients now *all* receive every event (the old polling delivered to whichever client polled first); undelivered rows are the offline buffer, flushed when a client connects; an event published in the instant its only subscriber vanishes is lost — same accepted class as Phase 9's "crash between fetch and notification" gap.

---

## Milestone B — Device protocol + server-side voice loop (2026-07-08)

Second VISION.md milestone, done. One authenticated `GET /device` WebSocket replaces **both** `/events` (Milestone A) and `/voice/listen` (Phase 10) — devices declare capabilities (`mic`/`speaker`/`display`/`camera`) in a `hello` handshake, and the backend owns the whole hands-free loop (wake word → STT → chat → TTS), so any hardware that can stream audio and play/render what it's told is a full Jarvis. See the "Device protocol + server-side voice loop" section of `CLAUDE.md` for the wire protocol, the capability-gating rules (events only to display devices — and why), the base64-WAV and per-connection-send-lock design decisions, and the browser-as-device-#1 breakdown (what stays HTTP: typed SSE chat, push-to-talk, manual play, image chat).

Key mechanics: new `backend/device.py` owns everything (imports `agent`/`events`/`voice`/`config`, never `main`); mic frames are **dropped while a chat round is running** (`busy` flag) so minutes-long local-CPU rounds never bloat the receive buffer or queue stale audio; socket-origin approvals are pushed as `{"type":"approval"}` (display devices answer over the socket; speaker-only devices get the description folded into the spoken reply and auto-denied, the `_briefing_loop` pattern); `events.py` and `_events_loop`/`_push_due_events` are untouched — `events.subscribe()` just receives a duck-typed `DeviceConnection` instead of a raw WebSocket.

**Verification:** 108/108 tests pass (11 new in `tests/test_device.py`; `test_events.py` shrank to the endpoint-free `publish()` unit test); `npx tsc --noEmit` clean; live e2e against the real backend (qwen3:8b + Kokoro): hello → text chat → user echo + jarvis display + valid RIFF WAV `speak`; reserved `image_frame` → error with socket left open; tokenless connect rejected (HTTP 403 pre-accept, the same behavior the old endpoints had — TestClient maps it to close 1008). **Not live-verified (needs a physical mic):** the browser Always-Listen wake-word flow and voice-initiated approvals end-to-end — the state machine is covered by tests with monkeypatched `voice` fns, but real-mic behavior inherits Phase 10's "tuning expected" caveat.

---

## Milestone C — Remote access + PWA (2026-07-08, revised 2026-07-09 to Cloudflare Tunnel)

> **Decision revised the next day:** the user pivoted from Tailscale to a **public Cloudflare Tunnel at `https://jarvis.m4tthew.org`** — the per-device Tailscale app-install/sign-in was exactly the ceremony they didn't want, and m4tthew.org was already on their Cloudflare account. Trade-offs re-presented and accepted informed: the JWT password becomes the only gate (mitigated: `/auth/login` rate-limited 5/min via the new `backend/ratelimit.py`, keyed on `CF-Connecting-IP` because behind cloudflared everything reaches uvicorn from 127.0.0.1; strong credentials via `POST /setup/secure` made mandatory *before* the DNS record was created), and TLS terminates at Cloudflare's edge. Cloudflare's ~100s idle timeout on the minutes-long silent streams turned out to need **zero code** — sse-starlette pings every 15s and uvicorn's websockets impl protocol-pings every 20s by default (verified during planning; live fallback if ever needed: a periodic `{"type":"ping"}` in `device.py`). Everything below the decision paragraph carried over unchanged because the implementation was origin-agnostic (single-origin static serving, same-origin `apiBase()`, PWA). **Step-by-step setup/ops guide: `REMOTE_SETUP.md` at the repo root** — written because the user explicitly asked for very clear setup instructions. The original Tailscale rationale is kept below as decision history.

Third VISION.md milestone, done — the paused Phase 5, resolved. **Original decision (superseded, see above):** Tailscale + `tailscale serve`, over Cloudflare Tunnel. Deciding factors for this setup specifically: (1) network-level gate — a device must be signed into the tailnet before it can even attempt a connection, so the JWT isn't the only thing between the internet and a shell-capable backend whose approval prompts travel the same channel; (2) no proxy idle-timeouts — Cloudflare drops quiet connections around 100s, and a local-CPU chat round is ~221s of silence on the `/device` socket / SSE stream, so Tunnel would have needed keepalive engineering just to function; (3) mic audio stays end-to-end encrypted (Cloudflare terminates TLS at its edge); (4) the "Tailscale is super extra" objection from the first attempt was mostly self-inflicted plumbing (`tailscale ip -4` + hand-pasted CORS entries) — MagicDNS + `serve` gives a stable HTTPS hostname with none of that. The real remaining per-device cost: the phone runs the Tailscale app signed into the account, occupying its one VPN slot.

**What changed (see the CLAUDE.md section for the architecture):**
- `main.py` grew a catch-all static route serving `frontend/out/` — single origin for frontend + API + `/device`, so the tunnel's one ingress rule is the entire path in, the backend keeps its localhost bind **permanently** (the "don't re-add `--host 0.0.0.0`" rule is now satisfied by design, not deferred), and no remote CORS entry exists because remote requests are same-origin. Resolver mirrors `desktop/main.js` (exact file → `+.html` → `404.html`) with a traversal guard; `_FRONTEND_OUT` uses the `config.py` frozen-path fallback pattern and is monkeypatched in tests.
- `apiBase()` returns `window.location.origin` unless the page is on port 3000 (dev/Electron → `hostname:8000`). HTTPS pages derive `wss://` device URLs automatically.
- `ACCESS_TOKEN_EXPIRE_MINUTES=43200` (30 days, user-approved) in `.env` — hourly re-login on a phone was untenable, and an expired token left the `/device` reconnect loop failing silently forever.
- PWA (Phase 8, undeferred): `manifest.json`, PIL-generated orb icons (192/512/512-maskable/apple-touch), `layout.tsx` metadata/viewport, and a minimal `sw.js` service worker (registered via `app/sw-register.tsx`). The plan assumed no SW was needed; in practice browsers wouldn't offer install without one, so it exists only to meet the install criteria — pass-through fetch, no caching. iOS "Add to Home Screen" is Safari-only regardless.
- Production run command is `python run_packaged.py` (no `--reload`); `next dev` is now only for frontend iteration.

**Setup completed this session (Cloudflare Tunnel):** `cloudflared` installed via winget; `cloudflared tunnel login` (user authorized the m4tthew.org zone) → `tunnel create jarvis` (UUID `8aeab5a6-…`) → `%USERPROFILE%\.cloudflared\config.yml` (ingress `jarvis.m4tthew.org` → `http://localhost:8000`) → `tunnel route dns` created the CNAME → the tunnel runs as an auto-start **Windows service** (the stock `service install` mis-set the binPath to the bare exe with no `tunnel run` and hung in StopPending; repaired by deleting and recreating the service with the full `--config … tunnel run jarvis` command — see the scratchpad repair script pattern if it recurs). `JARVIS_PASSWORD` was changed off `changeme` via `POST /setup/secure` (which also rotated the JWT secret) **before** the DNS record went live; the weak-secret startup warning no longer fires. Full reproducible guide: `REMOTE_SETUP.md`.

**Verification:** 114/114 tests pass (5 static-serving tests + the `/auth/login` 429 rate-limit test in `test_main.py`). Verified **live through the tunnel** at `https://jarvis.m4tthew.org`: login page + manifest + icons + `_next` assets 200, login with the new password works and `changeme` is rejected, the 5/min rate limit fires (proving the `CF-Connecting-IP` keying), and the `/device` socket connects over `wss://` and survives 45s idle (uvicorn's 20s pings hold it — no keepalive code needed). The user installed the PWA on iPhone (Safari). **Still not verified (needs a physical mic):** browser/phone Always-Listen wake word, voice approvals, and the phone-mic iOS caveats (Safari ignores the 16kHz AudioContext request; push-to-talk records mp4/AAC not webm). **Operational caveat:** the tunnel service is permanent, but the backend must be running (it isn't a service — launch the Electron tray app or `python run_packaged.py`), else the site 502s.

**Accepted notes:** slowapi rate-limits key on remote address = always 127.0.0.1 behind `serve` (single user, fine); one mic device at a time (process-global wake-word model, documented in `device.py`); the user's long-running backend instance predates these changes and needs a restart to pick them up.

---

## What's Next

- **The roadmap after Phase 40 lives in `VISION.md` (repo root)** — the agreed direction is device-agnostic Jarvis (unified event channel → device WebSocket protocol + server-side voice loop → remote access decision → scene memory). **Milestones A, B, and C are done — see their sections above** (C revised to a Cloudflare Tunnel at jarvis.m4tthew.org; setup guide in `REMOTE_SETUP.md`). Next is Milestone D (scene memory skeleton).
- **Phases 6, 7, 8, 9, 10, 12, 13, 14, 16, 17, 18, 19, 20, 21, 22, 23, 24, and 25 are done** (Phase 8's PWA shipped with Milestone C) â€” see their dedicated sections above.
- **Phases 26–29 are fully done** — all 12 tasks shipped on 2026-07-06. See the “Phases 26–29” section above for commit hashes.
- **Phases 30, 31, 32, 33, 34, 35, and 36 shipped on 2026-07-06** (weather, Spotify, GitHub, system monitoring, briefings, conditional reminders, clipboard) — one commit each, see their sections above for status notes. Spotify and GitHub-via-chat still need credentials in `.env` (see their sections); briefings are off by default (`BRIEFING_ENABLED`).
- **Phase 41 (Settings tab + onboarding wizard) shipped 2026-07-07** — all integration setup is now in-app; see its section above. The Electron installer rebuild to bundle the new frontend is still pending (see the Phase 13 staleness note).
- **Phase 37 (finance tracking) shipped 2026-07-07** — CSV import + LLM categorization + spending summaries; see its section above.
- **Phase 38 (Discord send) shipped 2026-07-07** — approval-gated `discord_send` via REST; needs `DISCORD_BOT_TOKEN` + `DISCORD_DEFAULT_CHANNEL_ID` (Settings tab) before live use. Other platforms (Slack/SMS/WhatsApp) remain opt-in later additions; see its section above.
- **Phase 39 (image generation) shipped 2026-07-07** — local sd-turbo via diffusers, GPU-ready with CPU fallback, images inline in chat; see its section above (incl. the CUDA-torch reinstall note for a future GPU machine).
- **Phase 40 (autonomous tasks) shipped 2026-07-07** — approval-gated `run_task(goal)` background sub-agent, ungated tools only, results via `/task-results/due` polling. **Heads-up for local-CPU use:** one tool-schema-laden qwen3:8b round costs ~3.5 min on this machine, so multi-step tasks realistically need the 900s default timeout or more — see the Phase 40 section. All 40 numbered phases are now built (Phases 5/8/11 remain paused/deferred by explicit decision).
- **Run `cd backend && pytest` before committing any change to `agent.py`, `memory.py`, or `main.py`** — 49 tests cover the tool-call/approval state machine and memory persistence; not wired into CI, so this is a manual habit.
- **The backend venv had drifted** — several phases' deps (caldav, kokoro-onnx, pypdf, playwright, sse-starlette) were missing until reinstalled on 2026-07-06. If an import fails on startup, `pip install -r requirements.txt` before debugging further.
- **`llava` is now pulled (2026-07-07, via the Phase 41 installer)** — Phase 16's `screenshot` tool and Phase 22's `watch_screen` are no longer blocked on a missing vision model.
- **Phase 25 (JARVIS holographic avatar) is done** — canvas orb with rotating rings, audio waveform, and two-column HUD layout. `npx tsc --noEmit` clean; `npm run dev` at 596 modules confirmed.
- **Phase 24 (browser automation) is done** â€” `browser_navigate`, `browser_click`, `browser_fill`, `browser_submit`, `browser_get_text`, `browser_close` verified directly; 40/40 tests pass. `playwright install chromium` required as a one-time setup step if not already done.
- **Phase 11 (custom "Jarvis"-only wake word)** â€” not started, needs training a model from scratch (synthetic speech generation + classifier training). See its section above.
- **Phase 5 (remote access)**: resolved as VISION.md Milestone C (2026-07-08, revised 2026-07-09) — Cloudflare Tunnel at `https://jarvis.m4tthew.org`, see that section above and `REMOTE_SETUP.md`. The Phase 5 section further up records the original attempt/pause and is historical.
- **Phase 2 continuation**: ProtonMail, once Bridge is set up on a paid plan.
- Revisit the Known Issue above once a stronger model is in place â€” with now 40+ tools registered (Phases 30–36 added ~15 more), `llama3.1:8b`'s tool-call judgment is increasingly unreliable.
- **Phase 16's known related risk (screenshot path system-prompt priming) is flagged, not reproduced** â€” see its section above. If the screenshot tool is ever seen hallucinating a tool call instead of describing the captured desktop, this is the first thing to check.
- **Phase 13's frontend is stale** â€” the packaged static export still predates Phase 12's HUD redesign. Run `npm run build` in `frontend/` before the next `npm run dist` in `desktop/`.
- **Phase 21 PyInstaller note**: next Phase 6 rebuild needs `--collect-all kokoro_onnx --collect-all espeakng_loader --collect-all phonemizer` added to the pyinstaller command.
