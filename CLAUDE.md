# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project overview

Jarvis is a personal AI agent — agentic (takes real actions), persistent memory, accessible from any device. Not a chatbot.

## Stack

- **Backend:** FastAPI + Python 3.12, LiteLLM (multi-provider LLM abstraction), SQLite + ChromaDB (memory)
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
uvicorn main:app --reload
```

Backend runs at `http://localhost:8000`. Docs at `http://localhost:8000/docs`.

Generate a JWT secret: `openssl rand -hex 32`

## Key architecture

```
backend/
├── main.py       # FastAPI app, CORS, rate limiting, routers
├── config.py     # All env vars loaded here — single source of truth
├── auth.py       # JWT login (/auth/login) + get_current_user dependency
├── agent.py      # LiteLLM calls + tool routing (Phase 1b)
├── memory.py     # SQLite facts + conversation history (Phase 1c)
└── tools/
    ├── __init__.py   # TOOLS registry dict — register tools here
    ├── search.py     # Tavily web search (Phase 1d)
    ├── computer.py   # App/file control (Phase 3)
    └── email/        # Email provider abstraction (Phase 2)
```

## Build phases

| Phase | What | Status |
|---|---|---|
| 1a | Repo + structure + config + auth | Done |
| 1b | `/chat` endpoint — LLM responds via LiteLLM | Next |
| 1c | Memory — SQLite facts + history | Pending |
| 1d | Web search tool (Tavily) | Pending |
| 1e | Next.js chat UI | Pending |
| 2 | Email (Gmail → Outlook → ProtonMail) | Later |
| 3 | Computer control | Later |
| 4 | Voice (Whisper STT + ElevenLabs TTS) | Later |
| 5 | Remote access (Tailscale or Caddy + domain) | Later |

## Security rules

- All secrets in `.env` — never commit it (it's gitignored)
- JWT auth required on every route except `/health` and `/auth/login`
- Email must use OAuth2 — never store user passwords
- Code execution (Phase 3): isolated subprocess with hard timeout
- `CORS_ORIGINS` in `.env` — only add origins you control
- Before exposing to the network: set a strong `JWT_SECRET` and `JARVIS_PASSWORD`

## LLM provider switching

LiteLLM maps `LLM_PROVIDER` to the right SDK automatically:

| `LLM_PROVIDER` | Model used | Key needed |
|---|---|---|
| `claude` | claude-sonnet-4-6 | `ANTHROPIC_API_KEY` |
| `openai` | gpt-4o | `OPENAI_API_KEY` |
| `gemini` | gemini-1.5-pro | `GOOGLE_API_KEY` |
| `ollama` | value of `OLLAMA_MODEL` | none (local) |

## Email provider pattern (Phase 2)

Abstract base class in `tools/email/__init__.py`. Each provider implements:
`list_inbox()`, `read_email()`, `draft()`, `send()`.
Active provider selected via config — agent never touches provider-specific code.
