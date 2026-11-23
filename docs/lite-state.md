# Jarvis Lite — current state (dev handoff)

Last updated 2026-11-21 (Lite 0.17.0). User-facing guide: `docs/jarvis-lite.md`.

## What it is

A barebones, standalone Windows desktop app that lives in this repo but shares
no code with Full Jarvis. Chat goes to NVIDIA NIM (`nvidia/nemotron-3-ultra-550b-a55b`
by default since 0.16.0; see "Default model benchmark" below). The composer saves a device-wide model choice in the history
database. **Use app default** restores the model set by `JARVIS_LITE_MODEL`
or the built-in default. Everything else is opt-in plugins.

| | Full Jarvis | Jarvis Lite |
|---|---|---|
| Code | `backend/`, `frontend/`, `desktop/` | `lite/`, `desktop-lite/` |
| Data | `backend/` DBs | `~/.jarvis-lite/` (`JARVIS_LITE_HOME`) |
| Secrets | keyring entries for Jarvis | keyring under `jarvis-lite/<profile-hash>` |
| Port | 8000 | 8001 from source; packaged sidecar picks its own (8002 seen) and announces `JARVIS_LITE_PORT=` |

Lite imports nothing from `backend/`. Keep it that way.

## Layout

- `lite/server.py`: FastAPI app, loopback-only + same-origin checks; `/api/chat`
  runs the NVIDIA tool loop (max 3 rounds, last round withholds tools).
- `lite/plugins.py`: catalog loaded from `lite/plugin_packages/*/manifest.json`
  (manifests are read, never executed). Kinds: `entries` (local text, e.g.
  Notes/Templates) and `connector` (code-backed, e.g. Google).
  Mentions: `mention` (entries) or `mentions: {Name: source}` (connectors).
- `lite/plugin_packages/google_workspace/`: OAuth (`oauth.py`), Google REST
  (`google_api.py`), preview/confirm writes (`actions.py`), router + chat hooks
  (`__init__.py`).
- `lite/static/`: vanilla ES modules (no build step). `chat.js`, `mentions.js`,
  `plugins.js`, `google-workspace.js`, `google-actions.js`.
- `desktop-lite/`: Electron shell + `build-installer.ps1` (PyInstaller sidecar
  → electron-builder NSIS, x64, unsigned).

## Plugin → chat contract

A connector router exposes two hooks that `server.py` collects:

- `router.context_sources[source](source, id, version)`: resolves an
  `@Mention` attachment at send time; returns `{title, content}` or `None` if
  the item no longer matches the previewed version hash (→ 409 `context_stale`).
- `router.chat_tools()`: async; returns `{name: (openai_tool_schema, runner)}`
  only while the plugin is enabled and connected. `runner(args)` returns
  `(text_for_model, activity_label | None, proposal | None)`.
  - Read tools (`search_gmail`, `search_calendar`) return results + an activity
    label shown as "Jarvis checked …".
  - Draft tools (`draft_email`, `draft_calendar_event` create-only) return a
    **proposal** with a one-time `confirmation_token`. The token goes ONLY to
    the UI (`proposals` in the chat response), never to the model. The UI opens
    the plugin's Review dialog; `/actions/confirm` performs the write. Tokens
    last 10 min (`PREVIEW_LIFETIME`).

Invariants (tested): attachments and tool results reach only that turn's
NVIDIA request and are not stored in history; the model never sees a
confirmation token; no tool writes to Google without user confirmation.

The composer has built-in file and folder pickers. The renderer keeps selected
file handles for the session and reads only files opened for preview. The
backend receives the approved text snapshot on send through `file_context`.
Folder selection grants no backend filesystem access.

## Hey Jarvis plugin (wake word)

`lite/wake.py` runs openWakeWord's three ONNX models (melspectrogram →
embedding → `hey_jarvis_v0.1`) directly on onnxruntime: a streaming port of
`openwakeword.utils.AudioFeatures`, checked against openwakeword 0.6.0 on
synthesized speech (same scores within 0.01). Mic capture uses `sounddevice`
in the sidecar, only while the `wake-word` plugin is on.

- The sidecar talks to Electron over stdout lines: `JARVIS_LITE_BACKGROUND=0|1`
  (plugin on → tray icon, close hides to tray, start at sign-in with
  `--hidden`) and `JARVIS_LITE_WAKE` (show window, dispatch
  `jarvis-lite-wake` in the page).
- `lite/static/wake-word.js` records until 1.2 s of quiet, transcribes via
  `/api/transcribe` (allowed with Voice or Hey Jarvis on) and sends the text.
  It then calls `POST /api/wake/resume`; detection is paused for up to 30 s
  after a wake. A request counts as speech only after 300 ms above the
  adaptive threshold.
- Spoken replies (0.13.1) and follow-ups (0.15.0): a wake-word request's
  answer is read aloud. When it plays to the end (`speak(text, onEnd)`),
  `wake.followUp()` listens again for 5 s without the wake word. If nothing
  is said, or the transcript matches `DONE` ("thanks", "never mind", "that's
  all", the Whisper noise artifact "you"), it ends silently. Interrupt:
  "Hey Jarvis" while speaking (the listener is live during playback), or Esc,
  which stops playback and cancels any capture. A stopped reply never opens a
  follow-up. Checked live with a fake mic built from `/api/voice/speak` clips:
  wake → answer → follow-up answered → silence ended it; Esc cut off a long
  answer.
- Models are staged by `desktop-lite/stage-wake.py` from the openWakeWord
  v0.5.1 release with pinned SHA-256s into `.build/wake-models` (shipped as
  `resources/wake-models`). `hey_jarvis_v0.1.onnx` is CC BY-NC-SA 4.0
  (non-commercial).

## Chat organization (delete, archive, folders)

`history.sqlite3` has a `folders(id, name, created_at)` table and
`conversations.folder_id` / `conversations.archived_at`; `History.initialize()`
adds the columns to older databases in place. Routes: `GET /api/conversations`
(`?archived=true` for the Archived view; also returns `folders`),
`PATCH /api/conversations/{id}` (`archived`, `folder_id`), `DELETE
/api/conversations/{id}` (hard delete with messages and sources),
`POST /api/folders`, `PATCH`/`DELETE /api/folders/{id}` (deleting a folder
moves its chats back to Recents). Sending into an archived chat unarchives it.
The sidebar UI lives in `lite/static/chat-list.js` (folder groups, per-chat
menu, confirm and folder-name dialogs, Archived view); `sidebar.js` search
filters across folders.

## Google setup (done for the owner)

- Cloud project `jarvis-lite-515301` on dudleym707@gmail.com, External/Testing,
  test user dudleym707@gmail.com; scopes `gmail.readonly`, `gmail.send`,
  `calendar.events.owned`; Desktop OAuth client "Jarvis Lite Desktop".
- Google's token endpoint REQUIRES the Desktop client secret (verified). Build
  with `-GoogleClientId` and `-GoogleClientSecret` (or
  `JARVIS_LITE_GOOGLE_CLIENT_ID/SECRET`); they're written to the gitignored
  `desktop-lite/.build/app-client-id.txt` and bundled. Never commit them.
- Testing mode → refresh tokens expire ~7 days; user must reconnect.

## Releasing (for testers)

Bump `desktop-lite/package.json` (and the two root entries in
`package-lock.json`), commit, push, then run:

```powershell
powershell -ExecutionPolicy Bypass -File .\desktop-lite\release.ps1 -WhatsNew "One line on what changed."
```

It refuses to run with uncommitted or unpushed changes or an existing tag,
builds with the Google client ID from `.build/app-client-id.txt`, and
publishes `Jarvis-Lite-Setup-<version>.exe`, its `.blockmap` and `latest.yml`
as Release `v<version>` (marked Latest) on the **public** repo
`Kaazmo7/jarvis-lite-releases`. That repo holds only release assets and a
README; source stays in this private repo. The public repo exists because
electron-updater can't read a private repo's releases without a token built
into the installer.

Auto-update (0.14.0+): `desktop-lite/main.js` `configureAutoUpdates()` uses
electron-updater's GitHub provider from `build.publish` in `package.json`.
It checks at launch and every 12 h, asks before downloading and before
restarting, stops the sidecar before `quitAndInstall(true, true)`, and
"Later" after a download sets `autoInstallOnAppQuit`. The `artifactName`
uses dashes so the asset name GitHub stores matches `latest.yml`; spaces
would become dots and break the download. Releases 0.13.1 and older are
`lite-v*` releases on the private repo and have no updater.

Google sign-in still needs each tester added as an OAuth test user. The
installer carries the desktop OAuth client ID and secret, which are now
publicly downloadable; Google treats installed-app secrets as non-confidential.
First-run onboarding is
the setup card in the empty chat (`#setup-card`), backed by
`docs/jarvis-lite.md#getting-started`.

## Default model benchmark

`lite/model_benchmark.py` sends graded tasks through `provider_turn`, so models
get exactly what the app sends. The easy set has 11 tasks × 2 runs: facts,
reasoning, format rules, chat memory, code run against tests, and Gmail tool use
and non-use. The `--hard` set has 7 tasks × 3 runs: multi-step math, strict JSON,
admitting it doesn't know, Roman-numeral code, and a prompt injection inside a
tool result.

Results on 2026-11-22:
- Gemma 4 31B (the old default) and GLM 5.3 Flash timed out. Both Gemma 3
  models return 404.
- Nemotron 3 Ultra and Nemotron 3.5 Super VL each scored 43/43. Ultra's
  slowest tenth was 7.5 s, Super's 14.7 s, so Ultra became the default.
- Lightning scored 42 and Nano Omni 41.
- Bolt is the fastest (0.2–0.6 s) but fails multi-step math.
- Step 5, Muse Glimmer, Kimi, MiniMax and Mistral Large lost points to timeouts
  or 429s under 4-way concurrency.

Rerun when NVIDIA's catalog changes. Users with no saved choice follow
`DEFAULT_MODEL`.

Picker list (0.17.0): `/api/models` shows NVIDIA catalog entries that are in
`CHAT_MODELS` or typed `llm`/`vlm`/`chat`, plus the user's saved IDs, which
appear even when the catalog doesn't list them. The dead Gemma 3/4 and GLM 5.3
Flash IDs were dropped from `CHAT_MODELS`. The four models that answered in the
benchmark but are untyped in the catalog were added (MiniMax M3.1 Flash, Muse
Glimmer, Nemotron 3 Nano Omni, Laguna XS 2.1). Saved IDs come from **Settings →
Connections → Your models**, are stored in the `custom_models` table, and are
capped at `MAX_CUSTOM_MODELS` (20). Routes:
`GET|POST /api/settings/custom-models` and
`DELETE /api/settings/custom-models?model=`.

## Testing

```powershell
backend\.venv\Scripts\python.exe -m pytest lite/tests -q   # 32 tests, ~6s
```

`test_static_scripts.py` runs `node --check` on every `lite/static/*.js`; the
Python tests never load the browser code, so this is the only guard against a
module SyntaxError blanking the UI (it happened once). **CI does not run
`lite/tests`** (it runs backend pytest only); run them locally.

Live checks were done by installing the build and driving
`http://127.0.0.1:<sidecar port>/` in Chrome. Hard-reload after reinstalling.

## Status (0.17.0)

Lite's chat workspace follows the [Open Claude design](https://github.com/Damienchakma/Open-claude).
The welcome screen, composer, sidebar, conversation view, plugins and settings use
the same light and dark palettes. Fonts and the Markdown renderer are bundled in
`lite/static/` so the interface can load offline. Search chats filters local titles.

Working and verified live: install/launch, collapsible sidebar, plugins tab,
Notes/Templates, Google connect, `@Notes`/`@Gmail`/`@Calendar` attach,
automatic Gmail/Calendar lookups, chat-drafted email → Review dialog
(cancelled in test; the confirm path is the same code the Plugins panel uses).

Known gaps / next candidates:
- Add `lite/tests` to CI.
- Calendar = primary calendar only; chat can create but not edit events.
- Installer unsigned; Google app in Testing mode.
- MCP connectors: deferred by the user.
