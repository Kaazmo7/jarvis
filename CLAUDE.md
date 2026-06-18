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
uvicorn main:app --reload
```

Backend runs at `http://localhost:8000`. Docs at `http://localhost:8000/docs`.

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
| 5 | Remote access | Paused — approach being reconsidered, see below |
| 6 | Background service — backend auto-starts, no manual terminal | Later |
| 7 | Memory & personality upgrade — conversation summarization, defined persona | Later |
| 8 | PWA wrapper — installable app-like UI on the existing Next.js frontend | Later |
| 9 | Proactive reminders/scheduling — Jarvis can notify unprompted | Later |
| 10 | Always-listening voice — wake-word, continuous capture | Later |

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

`backend/voice.py` wraps `faster-whisper` (STT, `base` model) and `piper-tts` (TTS, `en_US-lessac-medium` voice) — both run fully locally, no account or API key, replacing the originally-planned ElevenLabs TTS which would have needed one. Exposed via `POST /voice/transcribe` (multipart audio → text) and `POST /voice/speak` (text → WAV bytes), not as agent tools — voice is UI-level input/output, not something the model decides to invoke. Push-to-talk only: the frontend mic button fills the chat input rather than auto-sending, and replies are read aloud on demand via a "play" link rather than auto-playing. The Piper voice model (`backend/voice_models/`, gitignored) is a one-time manual download, same convention as `ollama pull`:
```
cd backend
python -m piper.download_voices --data-dir voice_models en_US-lessac-medium
```

## Remote access (Phase 5 — paused)

Backend run command is back to plain `uvicorn main:app --reload` (localhost-only) — the `--host 0.0.0.0` change from the Tailscale attempt was reverted since nothing uses it right now and there's no reason to widen LAN exposure for no benefit. The frontend's API base URL (`frontend/lib/api.ts`, `apiBase()`) still derives from `window.location` instead of a fixed `localhost:8000`, and `main.py`'s startup warning for default `JWT_SECRET`/`JARVIS_PASSWORD` still fires — both kept since they're harmless/beneficial regardless of remote-access plans. The remote-access approach itself (Tailscale vs. a tunnel service vs. something else) is being reconsidered — see `HANDOFF.md` for the discussion. Don't re-add `--host 0.0.0.0` without that decision being made first.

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
