# Continuing Jarvis Development

Jarvis is a local-first personal assistant: FastAPI/Python is the brain,
Next.js is the web interface, and Electron packages both into a desktop app.
This guide explains how to make safe additions without breaking voice, security,
or releases.

## Repository map

| Location | Purpose |
| --- | --- |
| `backend/` | FastAPI API, agent loop, SQLite memory, integrations, voice loop |
| `backend/tools/` | Narrow tool implementations; host-changing tools are approval gated |
| `frontend/` | Next.js UI and Settings/onboarding screens |
| `desktop/` | Electron shell, PyInstaller sidecar builder, installer configuration |
| `docs/` | Operational, security, voice, testing, and release documentation |
| `.github/workflows/release.yml` | Native Windows/macOS/Linux release builds |

## Start safely

1. Pull `main`, create a `codex/<short-name>` branch, and inspect `git status`.
   Never delete unrelated local files or generated training data.
2. Copy `.env.sample` to `.env`; never commit it. Rotate default credentials on
   first run.
3. Run the backend from `backend/` with `.venv\Scripts\uvicorn main:app --reload`.
   Run `npm run dev` from `frontend/` in a second terminal.
4. Test in the browser at `http://localhost:3000`. Use Settings/onboarding to
   configure integrations rather than hard-coding secrets.

## How to add a feature

Make the smallest complete vertical change. A new setting normally needs all of:

1. A typed field in `backend/config.py` with a safe default.
2. A `_FIELDS` entry in `backend/setup_api.py` describing secrecy and whether a
   restart is required.
3. A control in `frontend/app/settings/page.tsx`.
4. Focused tests under `backend/tests/`.
5. Documentation when a user or maintainer must make a choice.

For a new integration, return clear "not configured" and network-error messages;
do not make startup depend on it. For a computer action, preserve the approval
gate and remote blocking. Never add arbitrary shell execution to the native
voice fast path: it intentionally permits only explicitly allowlisted,
confirmation-gated local actions.

## Voice and scenes

Custom phrases in Settings are deterministic zero-LLM scenes. Keep them limited
to ungated Home Assistant and Spotify actions. Put aliases in
`backend/quick_commands.py` only when they map unambiguously to a configured
scene. Local voice status, mute, and calibration live in Settings → Voice.
Real microphone tuning and personal `Jarvis` verifier training require physical
recordings; see `docs/wakeword-training.md`.

## Test before committing

Run focused tests first:

```powershell
cd backend
.venv\Scripts\python.exe -m pytest tests\test_local_actions.py -q
```

Then run the relevant broader tests and frontend build:

```powershell
cd frontend
npm run build
```

If pytest cannot write the system temp directory, set `TEMP` and `TMP` to a
temporary folder inside the repository for that run. Do not treat an unrelated
missing dependency or test-environment permission error as a passing test.

Before committing, run `git diff --check`, review the diff, keep generated
assets untracked, and use one focused commit per feature/fix.

## Packaging and releases

Read `docs/releasing.md` before changing `desktop/`, version numbers, or GitHub
Actions. The short version: build locally for Windows verification, then publish
a new `vX.Y.Z` tag from `main` to produce all supported installers in GitHub
Actions. Never upload a binary to ordinary Git history.

## Documentation rule

Update the closest document in the same change whenever behavior, setup,
security posture, settings, or release steps change. Prefer concrete commands,
expected outcomes, and failure recovery over historical implementation notes.
