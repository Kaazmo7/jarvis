# Jarvis — Handoff Doc

Read this to get fully up to speed. This was written at the end of a WSL Claude Code session to hand off to a Windows Claude Code session.

---

## What Jarvis Is

A personal AI agent — not a chatbot. It takes real actions (web search, memory, eventually email and computer control), remembers the user across sessions, and will eventually be accessible from any device. Inspired by Iron Man's Jarvis/Friday.

**Repo:** https://github.com/Kaazmo7/jarvis (private)
**Local path:** `C:\Users\dudle\Projects\jarvis`

---

## Current Status — Phase 1 verified end-to-end, Phase 2 Gmail done

Phase 1 was built but never run end-to-end (Ollama was on Windows while the backend was in WSL2). This session got it running on Windows, found and fixed several real bugs along the way (see commit history), then built Gmail email tools for Phase 2.

| Phase | What | Status |
|---|---|---|
| 1a | Repo + structure + config + JWT auth | Done |
| 1b | `/chat` endpoint — LiteLLM multi-provider | Done |
| 1c | SQLite memory — facts + conversation history | Done, verified end-to-end |
| 1d | Web search — DuckDuckGo (no API key needed) | Done, verified end-to-end |
| 1e | Next.js chat UI — login + chat interface | Done |
| 2 | Email — Gmail done (IMAP/SMTP, app password); ProtonMail pending Bridge setup | In progress |
| 3 | Computer control | Later |
| 4 | Voice (Whisper + local TTS) | Later |
| 5 | Remote access (Tailscale) | Later |

---

## Get It Running Right Now

### Prerequisites on Windows
- Python 3.12+ installed
- Node.js installed
- Ollama installed and running with `OLLAMA_HOST=0.0.0.0`
- `llama3.2:1b` pulled: `ollama pull llama3.2:1b`

### 1. Backend

```powershell
cd C:\Users\dudle\Projects\jarvis\backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Create `.env` in the **project root** (`C:\Users\dudle\Projects\jarvis\.env`):
```
JARVIS_USERNAME=admin
JARVIS_PASSWORD=changeme
JWT_SECRET=replace-with-long-random-string
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=60
REFRESH_TOKEN_EXPIRE_DAYS=30

LLM_PROVIDER=ollama
ANTHROPIC_API_KEY=
OPENAI_API_KEY=
GOOGLE_API_KEY=
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=llama3.2:1b

APP_HOST=0.0.0.0
APP_PORT=8000
DEBUG=false
CORS_ORIGINS=http://localhost:3000
```

Generate a real JWT secret: `python -c "import secrets; print(secrets.token_hex(32))"`

Then run:
```powershell
uvicorn main:app --reload
```

Backend runs at `http://localhost:8000`. Docs at `http://localhost:8000/docs`.

### 2. Frontend

```powershell
cd C:\Users\dudle\Projects\jarvis\frontend
npm install
cp env.local.sample .env.local
npm run dev
```

`.env.local` just needs:
```
NEXT_PUBLIC_API_URL=http://localhost:8000
```

Frontend runs at `http://localhost:3000`.

### 3. Test It

1. Open `http://localhost:3000`
2. Log in with `admin` / `changeme`
3. Say "Remember that my name is Matthew" — Jarvis should save it
4. Say "What is my name?" — Jarvis should recall it from memory
5. Say "Search for the latest AI news" — Jarvis should call DuckDuckGo and summarize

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
  config.py        All env vars (pydantic-settings) — single source of truth
  auth.py          JWT login + get_current_user dependency
  agent.py         LiteLLM calls, tool loop, system prompt with injected facts
  memory.py        aiosqlite — conversations + facts tables
  tools/
    __init__.py    TOOLS registry {name: callable}
    search.py      DuckDuckGo async search (no API key)
    computer.py    Placeholder — Phase 3
    email/
      base.py      EmailProvider abstract base (list_inbox/read_email/draft/send)
      gmail.py     GmailProvider — stdlib imaplib/smtplib, app password auth
      __init__.py  Async tool wrappers + provider instantiation from config
```

---

## Key Decisions (don't relitigate these)

- **Python backend** — community consensus for AI agents, best LiteLLM/tool ecosystem
- **LiteLLM** — single interface for Claude, OpenAI, Gemini, Ollama. Swap provider via `LLM_PROVIDER` env var, nothing else changes
- **Ollama + llama3.1:8b** — local, no account. `llama3.2:1b` was tried first but its tool calling was unreliable (emitted tool calls as plain text, looped without ever producing a final answer); `llama3.1:8b` is the practical minimum for reliable tool use, still runs on CPU
- **DuckDuckGo** not Tavily — fully open source, no API key, no account
- **No Google Fonts** — removed from layout.tsx, system fonts only
- **JWT from day one** — single-user for now, designed for multi-device later
- **No OpenClaw** — had fundamental prompt injection flaws and deviant behavior
- **Email via IMAP/SMTP app passwords, not OAuth2** — OAuth2 isn't realistic for ProtonMail (no third-party OAuth for individual developers; Bridge is the only path) and is higher-maintenance for Gmail on a single-user personal project (unverified-app refresh tokens expire after 7 days). App passwords are stored in `.env` like other secrets, never the real account password.

---

## User Preferences

- **Fully open source** — no accounts, no paid APIs, no external service sign-ups
- **Simple over clever** — minimum code that solves the problem
- **Commit per feature** — no co-authored-by signatures on commits
- **Security first** — the platform is meant to be exposed to the internet eventually

---

## How the Tool System Works

Tools are registered in `backend/tools/__init__.py`:
```python
TOOLS = { "web_search": web_search }
```

Tool schemas (for the LLM) live in `backend/agent.py` in `_TOOLS`. The agent loops up to 3 times to handle chained tool calls. Memory tools (`save_fact`, `forget_fact`) are handled directly in `_run_tool`; everything else dispatches through the registry. Adding a new tool = add file in `tools/`, register in `__init__.py`, add schema to `_TOOLS` in `agent.py`.

---

## Phase 2 — Email

Gmail is implemented via `GmailProvider` (`backend/tools/email/gmail.py`) using stdlib `imaplib`/`smtplib` with an app password — no extra dependencies. Drafts are held in-memory in the provider instance (not Gmail's actual Drafts folder) and keyed by a generated UUID; `send_email` looks the draft up by that id. Drafts don't survive a backend restart — acceptable for a single-user tool where draft → send happens in one session.

Requires in `.env`: `GMAIL_EMAIL`, `GMAIL_APP_PASSWORD` (generate at https://myaccount.google.com/apppasswords, requires 2-Step Verification), and IMAP enabled in Gmail settings.

ProtonMail is not yet implemented — the user doesn't have ProtonMail Bridge installed (required, and only available on paid Proton plans). Revisit once Bridge is set up; it would plug into the same `EmailProvider` interface.
