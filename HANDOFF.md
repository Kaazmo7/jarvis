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

Phase 1 is fully built and verified end-to-end on Windows. Phase 2 (email) has Gmail working end-to-end, including a real test send to two external recipients. ProtonMail is not implemented (no Bridge available — see below).

| Phase | What | Status |
|---|---|---|
| 1a | Repo + structure + config + JWT auth | Done |
| 1b | `/chat` endpoint — LiteLLM multi-provider | Done |
| 1c | SQLite memory — facts + conversation history | Done, verified end-to-end |
| 1d | Web search — DuckDuckGo (no API key needed) | Done, verified end-to-end |
| 1e | Next.js chat UI — login + chat interface | Done |
| 2 | Email — Gmail done and verified (real send tested); ProtonMail pending Bridge | In progress |
| 3 | Computer control | Later |
| 4 | Voice (Whisper + local TTS) | Later |
| 5 | Remote access (Tailscale) | Later |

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
    api.ts         fetch wrappers for /auth/login and /chat

backend/
  main.py          FastAPI app — CORS, rate limiting, /health /me /chat
  config.py        All env vars (pydantic-settings). .env path resolved from
                    __file__, not cwd — see Bugs Fixed.
  auth.py          JWT login + get_current_user dependency
  agent.py         LiteLLM calls, tool loop (3 rounds, fails clean on
                    exhaustion), system prompt with injected facts
  memory.py        aiosqlite — conversations + facts tables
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
}
```

Tool schemas (for the LLM) live in `backend/agent.py` in `_TOOLS`. The agent loops up to 3 times to handle chained tool calls; if it exhausts all 3 without producing text, it fails clean (see Key Decisions). Memory tools (`save_fact`, `forget_fact`) are handled directly in `_run_tool`; everything else dispatches through the `TOOLS` registry. `_run_tool` catches exceptions from any tool call and returns them as an error string rather than crashing.

Adding a new tool = add file in `tools/`, register in `__init__.py`, add schema to `_TOOLS` in `agent.py`. Be aware: adding more tools makes the small local model worse at deciding when to call them (see Known Issue) — this isn't a reason to avoid adding tools, just something to expect.

---

## Phase 2 — Email

Gmail is implemented via `GmailProvider` (`backend/tools/email/gmail.py`) using stdlib `imaplib`/`smtplib` with an app password — no extra dependencies. Verified this session: `list_inbox`, `read_email`, `draft_email`, and `send_email` all tested directly against the real account, including an actual send to two external Gmail addresses.

Drafts are held in-memory in the provider instance (not Gmail's actual Drafts folder) and keyed by a generated UUID; `send_email` looks the draft up by that id. Drafts don't survive a backend restart — acceptable for a single-user tool where draft → send happens in one session.

Requires in `.env`: `GMAIL_EMAIL`, `GMAIL_APP_PASSWORD` (generate at https://myaccount.google.com/apppasswords, requires 2-Step Verification), and IMAP enabled in Gmail settings (Settings → Forwarding and POP/IMAP → Enable IMAP).

ProtonMail is not implemented — the user doesn't have ProtonMail Bridge installed (required for IMAP access, and only available on paid Proton plans). Revisit once Bridge is set up; it would plug into the same `EmailProvider` interface (`backend/tools/email/base.py`) alongside Gmail.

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

- **Phase 2 continuation**: ProtonMail, once Bridge is set up on a paid plan.
- **Phase 3**: Computer control — isolated subprocess with hard timeout (see Security rules in `CLAUDE.md`).
- Consider revisiting the Known Issue above once a stronger model is in place — re-verify chat reliability with the full 7-tool set.
