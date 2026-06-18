# Jarvis

Personal AI agent — chat interface, agentic tool use, persistent memory.

## Quickstart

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
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

API docs: `http://localhost:8000/docs`

## Status

See `CLAUDE.md` for full architecture, build phases, and security notes.
