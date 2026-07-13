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

## Onboarding overhaul (VISION.md Milestone AC)

First-run (and adding any integration later) is guided, validated, and confidence-inspiring instead of "paste values and hope".

**Test buttons everywhere** — `POST /setup/test/{integration}` (`llm`, `email`, `github`, `spotify`, `discord`, `telegram`, `homeassistant`) makes **one cheap real call** and returns `{ok, detail}` with the actual error, never an exception: a 1-token litellm round-trip on the configured provider/model (the brain-choice live validation), an IMAP login, `GET /user`, a Spotify token refresh, `GET /users/@me`, `getMe`, `GET /api/`. Unconfigured integrations fail cleanly with "not configured". 30s timeout. Wizard sections and the Settings health panel both drive these.

**Guided brain choice** — `ANTHROPIC_MODEL` is a proper Settings field (`anthropic_model`, default `claude-sonnet-4-6`; dropdown also offers `claude-sonnet-5`, `claude-opus-4-8`, `claude-haiku-4-5`); `agent._resolve_model` reads it for the claude provider (and as the unknown-provider fallback) instead of a hardcoded constant. The wizard's Brain step has a "Save & test brain" button — the live round-trip the user SEES working before continuing. Each cloud provider's key field carries a "get a key at…" link (Anthropic/OpenAI/Google consoles). The Ollama branch is guided end-to-end: an **Install Ollama** button (the `ollama_runtime` installer job — `winget install Ollama.Ollama`, with a friendly error if winget is absent), a **recheck** control, and the chat-model pull (`ollama_model` job) offered inline once the runtime is reachable, instead of deferring the model download to the last step.

**Guided Telegram pairing** — `POST /setup/telegram/pair` starts a `telegram_pair` job (the standard `_JOBS` machinery, so the frontend polls `/setup/install/status`): skips the getUpdates backlog (a stale message can't pair the wrong chat), then long-polls up to 2 minutes for the first incoming message and writes its chat id to `TELEGRAM_CHAT_ID`. Caveat (documented in the wizard): Telegram allows one getUpdates consumer — if the bridge loop is already polling, Telegram returns 409; pair first, then restart.

**Voice check step** — `GET /setup/voice/devices` lists sounddevice devices (index/name/inputs/outputs) feeding input/output pickers (saved as index strings into `audio_input_device`/`audio_output_device`); "Test speakers" plays a synthesized line through the existing `POST /voice/speak`; "Mic + wake word check" is a `voice_check` job runner that records 4s from the configured input and reports peak RMS vs `silence_rms_threshold` plus max wake-word score vs `wakeword_threshold` (wake-word part degrades gracefully if the model isn't installed).

**Security step forced on first run** — the wizard hides Skip on the Security step while `needs_onboarding` (default credentials) is true; nothing else blocks core chat.

**Setup health panel** — a persistent Settings section listing every integration as configured/not-configured with a Test button per row (reusing the same endpoints), so post-onboarding drift is visible at a glance. `/setup/status` gained a `telegram: {configured, paired}` entry.

Tests: `test_setup_api.py` +7 (anthropic_model resolution, unknown-integration 404 + auth, llm test round-trip via monkeypatched litellm, provider error surfaced, unconfigured integrations fail cleanly, pairing requires token, pairing writes chat id and skips backlog).
