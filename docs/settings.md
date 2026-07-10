# Settings tab + onboarding wizard conventions

> Split out of CLAUDE.md — detailed reference for this subsystem. Content preserved verbatim from the original phase/milestone notes.

## Settings tab + onboarding wizard (Phase 41)

All integration setup (LLM keys, Gmail, GitHub, Spotify, voice models, Ollama models, Playwright) is doable from the app: a `/settings` page (config editor + live status pills + one-click installers with progress) and a `/setup` first-run wizard (login auto-redirects there while default credentials are active).

**Conventions this added — follow them when touching config:**

- **All `.env` writes go through `backend/envfile.py`'s `write_env_values()`** — line-surgery replace/append preserving comments and order, atomic `os.replace`, rejects newlines in values. It also updates `os.environ` for the written keys: litellm's import `load_dotenv()`s the `.env` into the process env, and pydantic-settings gives env vars precedence over the file, so without the sync a fresh `Settings()` would keep the stale startup values. Callers serialize (bool → `"true"/"false"`, list → `json.dumps`).
- **`backend/setup_api.py`'s `_FIELDS` registry is the single source of truth** for which Settings fields are editable via the API, which are secrets (GET returns a `••••`+last-4 mask; the frontend only sends a secret when the user typed a new value), and which are `restart_required` (consumers that only run at startup: calendar, briefings, cors_origins). New Settings fields that should be user-editable get a `_FIELDS` entry + a form field in `frontend/app/settings/page.tsx`.
- **`jarvis_password`/`jwt_secret` are not in `_FIELDS`** — they only change together via `POST /setup/secure` (min 8 chars, fresh `token_hex(32)` secret). Old tokens die; the frontend re-logins silently using the username kept in localStorage since login.
- **After any config write**: `get_settings.cache_clear()` (auth's captured `Depends(get_settings)` is the same lru_cache object, so fresh values propagate), and re-run `agent.setup_llm()` if LLM fields changed.
- **Installer jobs** (`_JOBS`/`_TASKS` in `setup_api.py`, in-memory like `agent._PENDING`): `POST /setup/install/{name}`, 409 while running, snapshot polling via `GET /setup/install/status`. New installers = a runner coroutine + a `_RUNNERS` entry + a row in the frontend `INSTALLERS` lists.
- **Spotify OAuth runs in-app** (`POST /setup/spotify/connect`) — same flow as `tools/spotify_auth.py` (kept as fallback), browser opens on the backend machine (run it at the PC), refresh token written to `.env`, `tools.spotify._token_cache` cleared.
- **Frontend gotcha (fixed, don't reintroduce)**: don't gate initial page-load fetches on one `Promise.all` — a slow `/setup/status` probe can land a stale install-jobs snapshot after an Install click and clobber its running state. Set state per-fetch; set the running job optimistically after POST.

Tests: `tests/test_envfile.py`, `tests/test_setup_api.py` (72 total). The fixture patches `setup_api.get_settings` with an `lru_cache`d fake so `cache_clear()` works, and strips Settings keys from `os.environ` so the tmp `.env` actually governs.
