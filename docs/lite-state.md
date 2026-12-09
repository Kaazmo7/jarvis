# Jarvis Lite — current state (dev handoff)

Last updated 2026-11-21 (Lite 0.20.0). User-facing guide: `docs/jarvis-lite.md`.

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

## Voice for read-aloud replies (0.19.0, downloaded on demand since 0.20.0)

- `lite/voice.py` `speak()` uses Kokoro (`kokoro-onnx`, voice `bm_george`, the
  same as full Jarvis) once its files are ready. If Kokoro is missing or raises,
  it logs a warning (which shows in Copy diagnostics) and falls back to Windows
  System.Speech. Output is 16-bit mono WAV at 24 kHz.
- The voice is not in the installer. `KokoroPack` downloads the full-size
  `kokoro-v1.0.onnx` (325 MB) and `voices-v1.0.bin` (28 MB) from the kokoro-onnx
  GitHub release into `<home>/voice` (`%USERPROFILE%\.jarvis-lite\voice`). It
  checks each against `KOKORO_SHA256` (pinned on first download, since GitHub
  publishes none) and writes through `.part` files. Readiness is a size check.
  The download starts on its own only in the packaged app: at startup when
  Voice or Hey Jarvis is on, or when either is turned on. From source and in
  tests, the Settings button starts it, and full Jarvis's
  `backend/voice_models` copies are reused (still checksum-checked). Until
  it's ready, replies use the Windows voice; nothing waits on it.
- Settings → Preferences → **Natural voice** (`natural-voice.js`, `GET/POST
  /api/voice/pack`) shows Not downloaded / Downloading n% / Ready / failed with
  Try again. Diagnostics include its state.
- int8 was rejected: on this 12-thread laptop it ran at 0.4× real time, versus
  1.6× for full size. Moving the voice out of the installer brought it from
  674 MB back down to about 320 MB. 0.19.x installs had the voice bundled and
  download it again once after updating.
- Warmed in a background thread at startup when speech is available (about
  5 s). After that, a short first sentence takes about 1.4 s. Synthesis is
  serialized by `speech_lock` plus a Kokoro lock (espeak-ng isn't thread-safe).
- PyInstaller needs `--collect-all` for `kokoro_onnx`, `espeakng_loader`,
  `phonemizer`, `language_tags`, `csvw` and `segments` (JSON data files; see
  `docs/desktop.md`).
- Licenses: Kokoro-82M is Apache 2.0 and kokoro-onnx is MIT. espeak-ng (via
  espeakng-loader) is GPL-3.0.

## Backup model (0.20.0)

- `ModelUnavailable` (a subclass of `HTTPException`) marks failures that are
  the model's fault: NVIDIA 404, 5xx, timeouts, and a streamed reply that
  doesn't start within `FIRST_BYTE_SECONDS` (60 s). Once text flows, the reply
  gets 180 s.
- `converse()`'s `ask()` catches it once per turn, if no text has been shown
  yet. It switches the rest of the turn to `FALLBACK_MODEL` (Nemotron 3.5 Super
  VL, which tied the default in the benchmark), streams a status line, records
  the switch in diagnostics, and adds `fallback: {from, to}` to the result. The
  page then says which model answered.
- Auth (401/403), credits (402), rate limits (429) and bad requests never
  switch models.

## Sidecar packaging (0.19.1)

The Python sidecar is a PyInstaller **folder** build (`--onedir`).
`jarvis-lite-backend.exe` and its `_internal/` folder are copied into
`resources/` side by side, so `Path(sys.executable).with_name(...)` still finds
`whisper-base` and `wake-models`. The one-file build it replaced
unpacked itself to `%TEMP%\_MEI*` on every launch. With Kokoro's libraries that
took about 21 s, longer than Electron's old 20 s wait, so 0.19.0 raised the wait
to 90 s.

## Copy diagnostics (0.19.0)

Settings → Preferences → **Copy diagnostics** calls `GET /api/diagnostics`.
The report includes app version (`JARVIS_LITE_APP_VERSION`, set by Electron),
Windows version, model, saved-model count, whether a key is saved, plugins on,
and Hey Jarvis and speech state. It also includes the last 30 problems from
`lite/diagnostics.py`: WARNING+ from `lite.*` loggers and API errors with status
429 or higher, including streamed chat errors. It never includes keys or chat
text, and home paths become `~`.

## Streaming replies (0.18.0)

- The page posts to `/api/chat/stream`, which returns newline-delimited JSON:
  `status` (tool steps, such as "Checking Gmail", from `TOOL_STATUS`),
  `delta` (new visible text), `reset` (throw away text already shown), then
  one `done` (the same body `/api/chat` returns) or `error` (`status` +
  `detail`). `/api/chat` is unchanged. Both run `converse()`. The streaming
  turn runs as a task, so it is still saved if the page closes mid-reply.
- `provider_stream()` sends `stream: true` and builds the same message dict
  `provider_turn()` returns, including merged tool-call deltas. It hides a
  leading Gemma thought channel (`visible_text`). A reply that isn't
  event-stream (such as 202) falls back to `provider_turn`. Timeout is 180 s.
- `reset` is sent when a round turns into tool calls, before the research
  retry, and before the source check. The source check's revision is not
  streamed, so the spinner shows "Checking the answer against its sources"
  and `done` brings the final text.
- `live-reply.js` draws the pending reply. A spinner cycles through playful
  words (`WORDS`) with a seconds counter, a tool step replaces the word with
  its status, and streamed Markdown repaints once per animation frame.
  Hidden windows pause animation frames, so a hidden pane shows the text when
  it becomes visible.
- Spoken replies: `voicePlayback.speakStream()` speaks after the first
  sentence, then in chunks of at least 160 characters. `speechCut` never
  splits inside a code fence. Each chunk is synthesized while the previous
  one plays. A `reset` stops speech, and `done` then reads the final reply
  whole.
- Checked live from source: first text at 3.8 s, 26 repaints, then replaced
  by the saved reply. A wake request started speaking 2.2 s before the reply
  finished. From source, the first transcription can take about a minute
  while Whisper loads cold.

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

It refuses to run with uncommitted or unpushed changes or an existing tag.
It then runs `desktop-lite/check-models.py`, which sends one tiny request to
`DEFAULT_MODEL` and `FALLBACK_MODEL` with this PC's saved key, and stops if
either fails (`-SkipModelCheck` overrides). It builds with the Google client
ID from `.build/app-client-id.txt`, and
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
backend\.venv\Scripts\python.exe -m pytest lite/tests -q   # 75 tests, ~20s
```

`test_static_scripts.py` runs `node --check` on every `lite/static/*.js`; the
Python tests never load the browser code, so this is the only guard against a
module SyntaxError blanking the UI (it happened once). CI runs `lite/tests`
on every push and PR in the `lite` job of `.github/workflows/ci.yml`, on
`windows-latest` with only `lite/requirements.txt`, numpy and pytest.

Live checks were done by installing the build and driving
`http://127.0.0.1:<sidecar port>/` in Chrome. Hard-reload after reinstalling.

## Status (0.20.0)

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
