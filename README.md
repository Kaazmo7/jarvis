# Jarvis

A single-user personal agent: a tool-using chat loop, SQLite memory, and local voice, with a web UI, a desktop app, and a small satellite client.

The FastAPI backend owns the agent loop, memory, and voice pipeline, and it serves a Next.js UI. Electron packages that pair as a desktop app. A separate Windows app (Jarvis Lite) and a Raspberry Pi voice satellite run beside that stack, each in its own process. The chat model is selected with `LLM_PROVIDER`: local Ollama, or Claude, OpenAI, Gemini, NVIDIA, or Groq through LiteLLM.

## Screenshots

The Next.js UI, running locally against the FastAPI backend.

![Welcome screen, with the orb, suggestion chips, and the session sidebar](docs/images/welcome.png)

![Chat thread with a tool trace for get_weather and create_reminder](docs/images/chat.png)

The thread in the second shot is demo history written into the local SQLite database, so the transcript and tool names render without a model call. Home Assistant is not configured, which is why that panel asks for a connection.

![Settings, integrations tab, with every integration unset](docs/images/settings.png)

## What it does

- **Agent loop.** `backend/tool_registry.py` defines 78 tools (web, files, email, calendar, tasks, notes, Home Assistant, Spotify, GitHub, and others). Each turn offers a keyword-gated subset of that registry. `chat()` collects one streaming tool loop in `backend/agent.py`.
- **Approval gating.** Twenty tools pause for an explicit yes or no before they run (shell, files, screen, browser actions, sending email, and similar). Twenty tools are refused on a remote turn, which covers the public tunnel and the Telegram bridge. The two sets overlap. Membership is the `requires_approval` and `remote_blocked` flags on each tool.
- **Memory.** SQLite holds sessions, facts, reminders, tasks, notes, and contacts. Optional semantic recall stores embeddings in that same file and ranks them in process. It stays off unless `SEMANTIC_MEMORY_ENABLED` is set.
- **Local voice.** faster-whisper for speech to text, Kokoro for speech, and an openWakeWord "hey jarvis" model. The browser, the desktop app, and the Pi satellite share one `/device` WebSocket.
- **Other surfaces.** Workspace panels for a terminal, a browser session, and file diffs. Scheduled tasks and a `run_task` planner for multi-step work. Webhooks with their own bearer token. A first-run setup wizard and a settings UI for integrations.
- **Jarvis Lite.** `lite/` and `desktop-lite/` are a separate Windows app. Lite does not import `backend/`. Chat goes to NVIDIA NIM, and plugins (notes, Google, voice, computer use) are opt-in. See [docs/lite-state.md](docs/lite-state.md).

## Architecture

```mermaid
flowchart LR
  web["Next.js web UI"]
  desktop["Electron desktop"]
  satellite["Pi satellite"]
  telegram["Telegram bridge"]
  api["FastAPI backend"]
  agent["Agent loop"]
  llm["LiteLLM"]
  db["SQLite"]
  tools["Tool registry"]
  lite["Jarvis Lite"]
  nim["NVIDIA NIM"]

  web -->|"HTTP and WebSocket"| api
  desktop -->|"localhost"| api
  satellite -->|"/device WebSocket"| api
  telegram -->|"long polling"| api
  api --> agent
  agent --> llm
  agent --> db
  agent --> tools
  lite -->|"separate process"| nim
```

The packaged backend listens on `127.0.0.1` (`backend/run_packaged.py`). Remote access is a Cloudflare Tunnel that dials out to that localhost bind. See [docs/remote-access.md](docs/remote-access.md).

On a local turn, a host-changing tool call is stored in an in-memory approval record and the turn pauses until `POST /chat/approve`. On a remote turn, tools marked `remote_blocked` are refused before that pause exists, so a token that leaked through the tunnel or Telegram cannot drive a shell, read local files, or watch the screen. The gate is the registry flags, and `backend/tests/test_tool_gating.py` parametrizes over the live sets. Details: [docs/agent.md](docs/agent.md) and [docs/security.md](docs/security.md).

## Engineering

- **CI** ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs on push to `main` and on pull requests. Three jobs: backend pytest on Python 3.12 (569 tests), Jarvis Lite pytest on Windows (79 tests), and frontend vitest (74 tests) plus `npm run build`.
- **Evals** are separate from pytest and call the configured model. [backend/evals/tool_selection.jsonl](backend/evals/tool_selection.jsonl) has 21 cases. [backend/evals/task_planning.jsonl](backend/evals/task_planning.jsonl) has 6 cases, scored with tools stubbed so the run cannot send mail or write files. Runners: `backend/evals/run_evals.py` and `backend/evals/run_task_planning_evals.py`.
- **Releases.** `desktop/package.json` is at 1.0.8, and GitHub Release [v1.0.8](https://github.com/Kaazmo7/jarvis/releases/tag/v1.0.8) publishes Windows, macOS, and Linux installers. Jarvis Lite 0.19.1 is published as a release in [jarvis-lite-releases](https://github.com/Kaazmo7/jarvis-lite-releases/releases/latest). How a tag becomes installers: [docs/releasing.md](docs/releasing.md).
- **More depth** lives in [docs/](docs/): [agent](docs/agent.md), [tools](docs/tools.md), [voice](docs/voice.md), [memory](docs/memory.md), [device protocol](docs/device-protocol.md), [security](docs/security.md), [testing](docs/testing.md), [desktop](docs/desktop.md). [CLAUDE.md](CLAUDE.md) is the working map of the repo.

## Quickstart

End users on Windows can download `Jarvis Setup <version>.exe` from the [latest release](https://github.com/Kaazmo7/jarvis/releases/latest) and follow [docs/installing.md](docs/installing.md), including the first-run `admin` / `changeme` login.

Developers:

```bash
cp .env.sample .env
openssl rand -hex 32   # paste into JWT_SECRET in .env

cd backend
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --reload
```

On Linux, PyPI's default `torch` wheel is the large CUDA build. CI installs the CPU wheel first. Do the same before `pip install -r requirements.txt` if you do not want that download. See [.github/workflows/ci.yml](.github/workflows/ci.yml).

API docs: `http://localhost:8000/docs`

The UI, in a second terminal:

```bash
cd frontend
npm install
npm run dev
```

App: `http://localhost:3000`. The dev server expects the API on port 8000. Leave uvicorn on localhost. The tunnel is the remote ingress.

Contributor workflow, tests, and release steps: [CONTRIBUTING.md](CONTRIBUTING.md), [docs/contributing.md](docs/contributing.md), [docs/testing.md](docs/testing.md), [docs/releasing.md](docs/releasing.md).

Jarvis Lite installs from the [Jarvis Lite releases](https://github.com/Kaazmo7/jarvis-lite-releases/releases/latest) page. Setup notes: [docs/jarvis-lite.md](docs/jarvis-lite.md).

## Repo layout

| Path | What it is |
| --- | --- |
| `backend/` | FastAPI app, agent loop, SQLite memory, voice, tool implementations |
| `backend/evals/` | Tool-selection and task-planning eval sets, run by hand against a live model |
| `frontend/` | Next.js App Router UI, exported and served by the backend in production |
| `desktop/` | Electron shell, PyInstaller backend build, installer config |
| `lite/` | Jarvis Lite server and plugins (separate from `backend/`) |
| `desktop-lite/` | Electron shell for Jarvis Lite |
| `satellite/` | Thin mic-and-speaker client for a Raspberry Pi. See [satellite/README.md](satellite/README.md) |
| `docs/` | Subsystem docs: security, voice, memory, releases, and the rest |
| `.github/workflows/` | CI (`ci.yml`) and multi-OS release builds (`release.yml`) |
