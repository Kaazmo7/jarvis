# Jarvis

Personal AI agent — chat interface, agentic tool use, persistent memory.

## Jarvis Lite

Lite is a separate Windows desktop app with NVIDIA NIM chat, local history,
and opt-in plugins. See [Running Jarvis Lite](docs/jarvis-lite.md) for the
installer build, setup, and source instructions.

## Installing the app (for users)

Just want to run Jarvis, not develop it? Download **`Jarvis Setup <version>.exe`**
from the [latest release](https://github.com/Kaazmo7/jarvis/releases/latest) and
run it — a setup wizard walks you through the rest. Full step-by-step (including
the first-run `admin` / `changeme` login and the brain choice) is in
**[docs/installing.md](docs/installing.md)**.

## Developer quickstart

```bash
# 1. Copy env and fill in your values
cp .env.sample .env

# 2. Generate a JWT secret
openssl rand -hex 32   # paste result into JWT_SECRET in .env

# 3. Install and run the backend
cd backend
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --reload
```

API docs: `http://localhost:8000/docs`

For the full contributor workflow, architecture map, testing expectations, and
release process, read **[docs/contributing.md](docs/contributing.md)** and
**[docs/releasing.md](docs/releasing.md)** before making a change.

## Status

See `CLAUDE.md` for full architecture, build phases, and security notes.
