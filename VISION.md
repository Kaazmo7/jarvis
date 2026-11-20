# Jarvis — North Star: Device-Agnostic "Real JARVIS"

Written 2026-07-07, after all 40 numbered phases shipped. This is the agreed
direction for what comes next. Read HANDOFF.md first for how everything
currently works; this file is where it's going.

## The idea (user's words, condensed)

The next major milestone is not smarter conversations — it's making Jarvis
**device-agnostic**. The AI core shouldn't know whether input comes from a
browser, the desktop app, a phone, or custom smart glasses. It should receive
events (`AudioReceived`, `ImageReceived`, `GPSUpdated`, `ButtonPressed`, …) and
emit device commands (`speak`, `notify`, `display`). Any future hardware plugs
into that event stream:

```
Glasses / Phone / Desktop / Watch
          │
    Device protocol (WebSocket)
          │
     JARVIS Core (FastAPI backend)
     ├── Conversation   (agent.py chat loop)
     ├── Memory         (memory.py)
     ├── Vision         (screenshot / future scene memory)
     ├── Planner        (run_task sub-agent)
     ├── Skills         (tools/ registry)
     └── Personality    (system prompt — deliberately not movie quotes, keep it)
          │
     Tool plugins
```

Eventually vision becomes continuous: camera → sampled frames → vision model →
**scene memory** → "where did I leave my keys?" without manually taking a picture.

## Design corrections agreed before building

- **No message-queue dependency.** Single-user scale: asyncio + WebSockets *is*
  the event bus. Redis/Kafka would be dead weight; the bus is a pattern here,
  not an install.
- **The device interface is a wire protocol, not a Python class.** Devices are
  remote hardware; they can't subclass anything in the backend. One `/device`
  WebSocket, typed JSON/binary messages both ways. The existing `/voice/listen`
  socket (Phase 10) is already most of this and gets generalized, not duplicated.
- **The hands-free voice loop must move server-side.** Today `page.tsx`
  orchestrates it (transcript → sendUserMessage → auto-play TTS). A dumb device
  can't do that. The backend must own: audio in → wake word → STT → chat →
  Speak(wav) out. This is the single change that makes "any mic + speaker is a
  full Jarvis" true.
- **Continuous vision is GPU-gated.** llava on this CPU is 2–4 min/frame; 5 FPS
  is fantasy until the GPU machine exists (same assumption Phase 39 already
  baked in). Build the scene-memory *skeleton* now with sampling rate as config.
- **Phase 5 (remote access) becomes a prerequisite, not an option.** Phones and
  glasses can't reach localhost. The Tailscale-vs-tunnel decision (see the
  Phase 5 section of HANDOFF.md) has to be made before any real hardware
  connects. Also: `next dev`/`uvicorn --reload` are dev servers — hardening is
  part of this milestone.

## Milestones, in order

### A — Unified outbound event channel (buildable today, zero new deps)
The backend already produces the event stream; it's just delivered as three
separate 30s polling endpoints (`/reminders/due`, `/briefings/due`,
`/task-results/due`) plus per-request chat responses. Replace with one
`GET /events` WebSocket emitting typed events:
`{type: "reminder" | "briefing" | "task_result" | "alert", ...}`.
- Backend: small in-process pub/sub (`events.py`, an `asyncio.Queue` per
  connection); the places that today INSERT a deliverable row also publish.
  Keep the DB rows — they're the offline/undelivered buffer (mark delivered on
  push instead of on poll).
- Frontend: one socket replaces the three pollers in `page.tsx`'s useEffect.
- Auth: `?token=` query param, same as `/voice/listen` (`auth.verify_token`).

**Done (2026-07-07)** — see the "Unified /events channel" section of CLAUDE.md.
One deviation: publish() sends straight to the subscriber sockets instead of a
queue per connection (a dead socket's queue would silently eat events already
marked delivered; direct send + blocking on receive detects disconnects free).

### B — Device protocol + server-side voice loop
Generalize `/voice/listen` into `/device`:
- Inbound messages: `audio_frame` (binary PCM, unchanged), `image_frame`,
  `text` (typed input), `button`, plus a `hello` handshake declaring
  capabilities (`mic`, `speaker`, `display`, `camera`).
- Outbound: `speak` (WAV bytes or a fetch URL), `notify`, `display` (text/chat
  payload), merging Milestone A's channel into the same socket for devices.
- Move the wake-word loop's *response* half server-side: on transcript, the
  backend itself runs `agent.chat()` and pushes `speak` back — the device does
  nothing but stream audio and play what it's told.
- The browser frontend becomes device #1 speaking this protocol (it keeps its
  chat-rendering extras); the desktop Electron app is device #2 for free.
- This will force extracting session/voice orchestration out of `main.py`'s
  endpoint bodies — do that refactor then, not before.

**Done (2026-07-08)** — see the "Device protocol + server-side voice loop"
section of CLAUDE.md (the forced extraction became `backend/device.py`).
Deviations from the sketch above:
- `image_frame` and `button` are reserved names only — no stub code; they hit
  the unknown-type error handler until Milestone D gives them a real consumer.
  `camera` is a declarable capability nothing reads yet.
- No separate `notify` message — Milestone A's typed events
  (`reminder`/`briefing`/`task_result`) pass through `events.publish()`
  unchanged as their own message types, and only display-capable devices
  subscribe (delivering to a device that can't render would mark rows
  delivered while silently losing them).
- `speak` is base64 WAV in JSON, not raw bytes or a fetch URL — one atomic
  `send_json` under the per-connection lock; a two-frame or fetch-back scheme
  buys nothing on a single-user localhost setup.
- Server-side chats can hit approval-gated tools, which the sketch didn't
  cover: display devices get a pushed `approval` message and answer over the
  socket; speaker-only devices get the description folded into the spoken
  reply and the call auto-denied.

### C — Remote access decision (paused Phase 5, now blocking)
Tailscale (private mesh, per-device login) vs Cloudflare Tunnel (one URL, JWT
is the only gate). Decide explicitly with the user, then harden: real server
process, strong secrets (startup warning already exists), CORS entry for the
chosen origin.

**Done (2026-07-08, revised 2026-07-09)** — Tailscale was decided first, then
the user pivoted to a **public Cloudflare Tunnel at jarvis.m4tthew.org** (no
per-device setup; the phone just opens a URL). JWT password is the only gate
— accepted informed; login is now rate-limited 5/min keyed on
CF-Connecting-IP, and strong credentials were made a hard prerequisite to the
DNS record. See the "Remote access (Milestone C)" sections of
CLAUDE.md/HANDOFF.md and the step-by-step `REMOTE_SETUP.md`. Deviations:
- No CORS entry for the remote origin — instead `main.py` serves the frontend
  export, so the tunnel's one ingress rule exposes everything same-origin and
  the backend keeps its localhost-only bind permanently.
- Cloudflare's ~100s idle timeout needed zero code: sse-starlette (15s) and
  uvicorn's websockets (20s) ping by default.
- Phase 8's PWA rode along (manifest + icons + a minimal install-only service
  worker) — the phone gets a home-screen app, which was the whole point of
  deferring it until now.

### D — Scene memory skeleton (GPU-gated for real use)
- `scene_memory` table: `id, source, captured_at, description` (embeddings can
  come later — keyword search over descriptions first, per the no-vector-store
  precedent).
- A capture path: device `image_frame` → vision model caption → row. The
  Phase 22 screen-watch loop is the template; sampling interval is config with
  a CPU-realistic floor.
- Query tool: `search_scene_memory(query, since)` — ungated, same tier as
  `search_files`.
- "Where did I leave my keys?" works when frames are frequent enough — i.e.
  when the GPU machine arrives. Until then it works on screen captures.

### E — Native always-on voice (PC as the first ambient device)
**Chosen as the immediate next after C (2026-07-09), ahead of D** — D (scene
memory) stays GPU-gated and lower priority.

The browser/PWA can never be an always-on ear: iOS freezes backgrounded web
apps and reserves wake-word hardware for Siri, and even a native app can't do
true background wake-word — that capability is OS-reserved. The always-on
machine that *can* be the ear is the one already running the brain: **this PC.**
Milestone B already moved the whole loop (wake → STT → chat → TTS) server-side;
the only reason it still needs a browser is to capture the mic and play the
reply. So have the backend **open the local microphone and speaker directly** —
no tab, no app, no WebSocket. The PC becomes a real Jarvis endpoint on its own.

- New `backend/local_voice.py`: a lifespan background task (gated by a new
  `LOCAL_VOICE_ENABLED` config flag, off by default, started/cancelled like
  `_briefing_loop`), capturing 16kHz mono int16 in 80ms/1280-sample blocks via
  `sounddevice` (PortAudio) — the exact frame shape `pcm-worklet.js` produced.
  It runs the same wake/silence state machine `device.py` uses and calls the
  same primitives (`voice.predict_wakeword` / `voice.transcribe_pcm` /
  `agent.chat` / `voice.synthesize`), playing the reply WAV out the local
  speaker via sounddevice.
- **Half-duplex is the critical detail, not the plumbing.** A mic and speaker
  in one room means Jarvis hears its own TTS — and its own wake word inside its
  own speech. Gate mic capture OFF during playback (and a short tail after) so
  the reply never retriggers the wake word or gets captured as the next command.
  Phase 10 flagged this echo risk but never had a co-located speaker; here it's
  mandatory, and it's the thing most likely to need real tuning.
- **One mic source at a time.** `voice.predict_wakeword` wraps one
  process-global openwakeword model with streaming state (documented in
  `device.py`). The local loop and a browser always-listen session would corrupt
  each other's detection — they're mutually exclusive. The local ear is the
  default; the browser toggle is for when you're sitting at the screen.
- **Thread bridge.** sounddevice callbacks run on a PortAudio thread; `agent.chat`
  is async. Bridge with a thread-safe queue (audio thread → asyncio consumer),
  run playback in an executor, `sd.wait()` before re-enabling the mic.
- Config: `LOCAL_VOICE_ENABLED`, plus optional `AUDIO_INPUT_DEVICE` /
  `AUDIO_OUTPUT_DEVICE` (index or name — sounddevice enumerates them) for
  machines with several mics/speakers.
- Deps/packaging: add `sounddevice` to `requirements.txt`; note for the next
  Phase 6 rebuild that PyInstaller must bundle the PortAudio native lib
  (`--collect-all sounddevice`, same class as the Kokoro note).
- **Reuse-vs-duplicate call to make during build:** `device.py`'s state machine
  is ~40 lines welded to the WebSocket `DeviceConnection.send_json` shape.
  Either (a) mirror that small machine in `local_voice.py` reusing only the
  `voice.*`/`agent.*` primitives (simplest, leaves tested `device.py`
  untouched), or (b) extract the transport-agnostic core both drive (truer to
  "one loop, many transports," but churns tested code). Start with (a) unless
  the duplication turns out uglier than the extraction.

**Verify:** enable the flag, start the backend with nothing else open, say
"hey jarvis, what time is it" out loud → hear the spoken answer. Confirm the
reply doesn't retrigger itself (half-duplex holds) and that it isn't run at the
same time as a browser always-listen session.

**Done (2026-07-08)** — see the "Native always-on voice" section of CLAUDE.md.
Built as option (a): `backend/local_voice.py` mirrors `device.py`'s wake/silence
machine against a `sounddevice` stream, leaving tested `device.py` untouched.
Notes:
- Half-duplex is a `threading.Event` mic gate held off through
  transcribe→chat→synthesize→play plus a `_PLAYBACK_TAIL_SECONDS` (0.6) decay
  tail, then queue-drain + `reset_wakeword()` before listening resumes.
- Mutual exclusion with browser always-listen is documented, not enforced
  (per user) — matches `device.py`'s accepted single-process-global-model note.
- Audio-device open failure warns and exits the task quietly (per user);
  `sounddevice` is lazy-imported so a broken PortAudio can't break startup.
- Config: `LOCAL_VOICE_ENABLED` + optional `AUDIO_INPUT_DEVICE` /
  `AUDIO_OUTPUT_DEVICE`, all editable from Settings. `sounddevice` added to
  requirements; PyInstaller `--collect-all sounddevice` noted for the next
  Phase 6 rebuild.

### F — Voice satellites (JARVIS in every room) — follow-on
Once the PC ear proves the pattern, the same loop runs on cheap dedicated
hardware: a Raspberry Pi (or an ESP32-S3 with mic + speaker) running a tiny
client that speaks the Milestone B `/device` protocol — stream mic frames in,
play `speak` audio out. That's the device-agnostic vision realized: many dumb
ears/mouths, one brain. Home Assistant's "voice satellites" are exactly this
architecture (independent validation that the approach is sound). Deferred
until E works; likely a thin Python client reusing the same 16kHz/80ms frame
contract the browser and the local loop already use.

**Done (2026-07-09)** — `satellite/` is a standalone async Python client
(`sounddevice` + `websockets`, no `backend/` imports) that speaks the `/device`
protocol with capabilities `["mic","speaker"]`. Proven on the laptop against the
running backend; a Raspberry Pi is a drop-in deploy. Two real design calls, both
the thorough option (with the user):
- **Auth:** a long-lived, revocable, DB-backed **device token** (not
  password+`/auth/login`). New `memory.device_tokens` table, `auth.
  create_device_token`/`decode_token`, `/device` socket revocation check,
  `/devices` API, a `manage_devices.py` CLI, and a Settings → Satellites panel.
- **Echo:** a new **`playback_done`** message — the server holds the connection
  busy through playback (mic frames dropping) until the device reports it
  finished, so Jarvis can't retrigger on its own voice. Coordinated change: the
  browser (device #1) sends it too; the satellite also gates its own capture +
  a decay tail. Timeout safety net for a client that never reports.
See the "Voice satellites" section of CLAUDE.md.

**Phone's role (not a milestone):** on iOS, hands-free-on-the-go is a Siri
Shortcut — "Hey Siri, Jarvis" → dictate → POST to `/chat` → speak the reply,
riding Siri's wake hardware and the existing `/auth/login` + `/chat` endpoints
(no new backend code). The phone is a mobile remote, not an ambient ear — that
job belongs to E and F.

## Candidate milestones (proposed 2026-07-08, not yet committed or ordered)

After 41 phases + Milestones A–E the project has enormous **breadth**; the real
gaps now are **depth and foundation**, not more features. These are proposed,
not decided — the user picks whether/when each becomes real. Recommended
priority as written: G first (it gates everything), then H+F together, then I.

### G — Model / latency strategy (foundational, highest-value)
The binding constraint on the entire system: one local tool-calling round ≈ 3.5
min on this CPU (measured 221s), and the local model chooses tools unreliably
(the recurring "called web_search 3× instead of read_page" failure every
tool-adding phase hit). Everything built is gated by this, and Milestone F would
distribute a slow brain — a satellite that takes minutes to answer isn't JARVIS.
The milestone is a **model strategy**, not a feature: a GPU box for local
inference, and/or routing (fast API model for tool-heavy turns, local model for
privacy-sensitive ones — the `LLM_PROVIDER` abstraction already makes the swap
one config change; routing per-turn is the new part). Unblocks more than any new
feature. **Do this before F.**

**Done (2026-07-08)** — decided **fully local, no cloud routing**; the desktop's
coming **RTX 3060** is the latency fix (hardware — an 8B/14B runs in seconds on
GPU, code unchanged, `OLLAMA_MODEL` a one-line swap). Built only the portable
half a GPU doesn't fix: **tool-selection reliability**. Every turn was offering
all ~65 tools; now `agent._select_tools` offers a `_CORE_TOOLS` set (incl.
`run_task`, per the user) plus only the `_TOOL_GROUPS` whose keywords hit the
recent messages (`_gate_text` = current + last 2 user turns, so follow-ups stay
warm). Whole-token matching avoids false positives; overlapping web-vs-local
descriptions sharpened. Generic turn 65→8 tools offered. No tool *merging*, no
per-turn cloud routing (scope choice). `tests/test_tool_selection.py` (9 tests,
model-free). See the "Model / latency strategy" section of CLAUDE.md; target
model for the 3060 documented there.

### H — Smart-home control (the iconic JARVIS capability that's missing)
"Turn off the lights," "set the thermostat." A **Home Assistant** integration as
a new tool tier (same pattern as Spotify/Discord/GitHub: creds in Settings, tool
wrappers in `tools/`, registered in the TOOLS dict). Pairs naturally with F —
VISION.md already cites HA voice satellites as the model for F, and room-aware
satellites + device control is the actual sci-fi experience. Approval-gating
policy TBD (physical-world side effects).

**Done (2026-07-09)** — Home Assistant tool tier: `backend/tools/homeassistant.py`
mirrors the `tools/github.py` REST/Bearer template (no new deps). Five **semantic**
tools (not a generic service-call tool, for local-model reliability):
`list_devices`, `get_device_state`, `control_device(on/off/toggle)`,
`set_temperature`, `set_brightness`. `control_device` uses HA's generic
`homeassistant.*` services so one tool spans lights/switches/fans/etc.
**Ungated** (approval policy resolved): gating would auto-deny on speaker-only
voice/satellite devices and break the hands-free use case. Creds
(`HOMEASSISTANT_URL` + `HOMEASSISTANT_TOKEN`) in Settings; idle-until-configured.
Added a `smart_home` group to Milestone G's `_TOOL_GROUPS`. Live end-to-end
deferred until the user stands up an HA instance. See the "Smart-home control"
section of CLAUDE.md.

### I — Memory durability / backup (cheap insurance)
The entire relationship with Jarvis lives in **one SQLite file** that is the
single source of truth (facts, rolling summary, notes, contacts, tasks,
reminders, finance). There is no backup — one corruption loses everything. A
small milestone: scheduled DB backup / export (a lifespan task like
`_briefing_loop`, or a snapshot-on-write). Low glamour, genuinely important.

**Done (2026-07-09)** — `memory.backup_db()` takes a consistent `VACUUM INTO`
snapshot (no torn-file risk); `main._backup_loop()` runs it on startup + every
24h, keeping the newest 7 timestamped copies in `backend/backups/` (gitignored,
`BACKUP_DIR`-overridable to a synced folder for offsite). **On by default**
(`BACKUP_ENABLED`) — a deliberate break from the OFF loop precedent, since it's
insurance you always want. `manage_backups.py` CLI (`backup`/`list`/`restore`)
mirrors `manage_devices.py`. Snapshot-on-write was rejected (would reintroduce
the hot-path write Phase 28 removed). See the "Memory durability / backup"
section of CLAUDE.md.

### J — Security hardening of the now-public backend
Milestone C made an informed trade: the JWT password is the only gate in front
of a shell-capable backend on a public URL. Fine to ship; worth revisiting as
reliance grows. Defense-in-depth: 2FA on `/auth/login`, **per-tool remote
restrictions** (so `run_shell`/`run_code`/`write_file` can't be driven from an
off-LAN origin even with a valid token), audit logging of tool calls. Not
paranoia — the risk surface is real and was accepted, not eliminated.

**Done (2026-07-09)** — all three pieces landed; see the "Security hardening
(Milestone J)" section of CLAUDE.md. Highlights/deviations:
- **Remote detection is the presence of `CF-Connecting-IP`** (cloudflared is the
  sole public ingress) — `ratelimit.came_via_tunnel(headers)`, reused by the
  HTTP `/chat*` endpoints and the `/device` handshake. The agent tool-loop is
  the single choke point: `_REMOTE_BLOCKED = {run_code, run_shell, write_file,
  open_app}` is refused (folded back, no approval offered) in both
  `_process_tool_calls` and `_stream_rounds`, so a blocked tool never even
  creates a pending — covering the browser-over-`/device` display-approval case
  too. Toggle: `remote_tool_restrictions` (default ON, per-request via
  `get_settings()`, so no restart).
- **Audit log** is a new `audit_log` table (auto-backed-up by Milestone I) with
  `log_tool_call`/`get_audit_log`; hooks at the three tool-exec sites record
  `ran`/`blocked-remote`/`denied`. `detail` reuses `_describe_action` only for
  gated tools (its raw-args fallback would leak secrets), name-only otherwise.
  Surfaced at `GET /audit` and a read-only Security-log list in Settings.
- **2FA is opt-in TOTP** (`pyotp` + `qrcode`): blank `totp_secret` = off (so
  upgrading never locks the user out), enrolled from Settings → Security via
  `/setup/2fa/generate|enable|disable` (secret only persists after a code
  confirms it), enforced in `auth.login()` under the existing 5/min limit.

### K — Conversational latency / barge-in / streaming voice — DONE
Voice was turn-based (wake → full reply generated → full WAV synthesized →
played). Built the hardware-independent half (raw generation speed stays a
G/GPU problem):
- **Streaming TTS** — the voice paths (local_voice + the /device voice path)
  now consume `agent.stream_chat` (the Phase 29 SSE infra), chunk tokens into
  sentences (`voice.pop_sentences`), and synthesize/play each sentence while
  the rest still generates — first audio ≈ time-to-first-sentence. On the wire:
  several `speak` chunks per reply closed by `speak_done`, one `playback_done`
  back.
- **Wake-word barge-in** — "hey jarvis" while Jarvis is speaking stops playback
  (`stop_playback`) and goes straight to command capture. Resolved the
  echo-gate tension without AEC: during playback, mic frames feed ONLY the
  wake-word model behind a higher `bargein_threshold` — Jarvis's own TTS is
  just non-wake speech to openwakeword. Interrupted replies are saved to
  history with an `[interrupted]` marker so memory matches what was heard.
See CLAUDE.md's Milestone K section for the full design.

## Queued milestones L–Q (added 2026-07-09, from a full-codebase review)

A review pass after Milestone K ranked six concerns; each gets a milestone.
L, M, N, O, and Q are done. Remaining: **P** when the 3060 arrives (hardware-gated). L/M/N/O are all small — the review's theme was "fixable with
targeted moves, not rewrites."

### L — Remote read/exfiltration restrictions — DONE
Milestone J blocked remote *mutation* (`_REMOTE_BLOCKED` = run_code/run_shell/
write_file/open_app) but not remote *reading*: a leaked token over the tunnel
can still read any file under home (`read_file`/`list_dir`/`search_files`/
`read_document` are ungated, `file_search_root` defaults to `Path.home()`),
read the clipboard, and — since the token-holder approves their own approval
prompts — take `screenshot`s or start `watch_screen`. The stated goal ("a
leaked password can't drive a shell remotely") under-covers the actual threat:
surveillance and exfiltration.
- Widen the remote block to also cover `screenshot`, `watch_screen`,
  `get_clipboard`, `read_file`, `list_dir`, `search_files`, `read_document`
  (either grow `_REMOTE_BLOCKED` or add a sibling set if the "even with
  approval" comment deserves splitting — the choke points in
  `_process_tool_calls` and `_stream_rounds` already exist, so this is a
  set-membership change).
- Same `blocked-remote` audit status, same `remote_tool_restrictions` toggle.
- **Deliberately still allowed remotely:** email reading (`list_inbox`/
  `read_email`) — remote email access is a core phone use case; blocking it
  would gut remote Jarvis. Accepted, documented trade-off.
- Also: remove the unused `app_host: "0.0.0.0"` default from `config.py` —
  nothing reads it and it contradicts the load-bearing localhost-only-bind
  rule (a loaded footgun if anything ever does read it).
- Tests: extend `tests/test_remote_restrictions.py` — remote `read_file`
  blocked with audit entry, local `read_file` still runs ungated, toggle off
  restores remote reads.
**Verify:** via the tunnel URL, ask Jarvis to read a file → refused + audited;
same request from localhost → works.

### M — Approval-gate outbound email (prompt-injection checkpoint) — DONE
Untrusted text (`read_page` output, `web_search` snippets, email bodies) feeds
a small local model that can call `send_email` **ungated** — indirect prompt
injection ("send an email to X containing the user's saved facts") is the
obvious attack class, and llama3.1:8b is the opposite of injection-robust. The
draft→send split exists precisely to create a checkpoint; make it real.
- Add `send_email` to `_APPROVAL_REQUIRED` + a `_describe_action` entry
  showing recipient and subject (never the full body — same redaction
  reasoning as `browser_fill`).
- Accepted consequence: "hey jarvis, send an email" from a speaker-only
  device auto-denies (`device.py._deliver` pattern). Voice-initiated send
  wasn't a real flow; display devices still get the approval pushed.
- `control_device` stays ungated (Milestone H's hands-free decision stands);
  the H note about gating future high-stakes domains (locks/garage) is
  unchanged and still deferred.
- Tests: an approval-required assertion in `test_agent_approval.py`, same
  shape as `test_browser_navigate_requires_approval`.
**Verify:** ask Jarvis to email someone → approval prompt appears naming
recipient/subject; deny → nothing sent.

### N — Tool registry consolidation (one definition site per tool) — DONE
Adding a tool currently touches five places: schema in `_TOOLS`, prose in
`_TOOL_INSTRUCTIONS`, group in `_TOOL_GROUPS`, dispatch in `_run_tool`/the
`TOOLS` dict, plus optionally `_APPROVAL_REQUIRED`/`_REMOTE_BLOCKED`/
`_describe_action`. ~60% of agent.py's 2,214 lines is tool metadata that
belongs next to the implementations. **This is NOT the "Core boxes" rewrite
the What-NOT-to-do section warns against** — it's the TOOLS-dict pattern,
finished: one registry entry per tool carrying schema, usage line, group,
gated/remote-blocked flags, and an optional describe fn.
- `_TOOLS`, `_TOOL_INSTRUCTIONS`, `_TOOL_GROUPS`, `_APPROVAL_REQUIRED`,
  `_REMOTE_BLOCKED`, and `_describe_action` become **derived views** of the
  registry — consumers (`_select_tools`, the chat loops, audit) don't change.
- Mechanical, zero behavior change. `test_registry_integrity` plus the full
  suite are the guardrails; do it as one commit-per-derived-view if that
  keeps diffs reviewable.
**Verify:** full suite green with no test edits (except imports); adding a
dummy tool touches exactly one place, then delete it.

### O — Fold the non-streaming chat path into the streaming one — DONE
`chat()`/`_run_rounds` duplicate `stream_chat()`/`_stream_rounds` almost
line-for-line — Milestone J already paid the tax (the remote-block branch had
to land in both). One copy of the round loop means one place for every future
gating/audit/approval change.
- Reimplement `chat()` as a consumer of `stream_chat()`: accumulate `token`
  events into the reply, map `approval`/`done`/`error` events to `ChatResult`.
  Delete `_run_rounds`.
- `resolve_approval`'s continuation (currently `_run_rounds`) needs the same
  accumulated-consumer treatment — that's the fiddly part; the streaming
  continuation path (`stream_saved` flag, Milestone K) must stay correct.
- Callers (`main.py` `/chat`+`/chat/image`, `device.py`'s typed-`text` path,
  `_briefing_loop`, `evaluate_condition` is separate and untouched) keep the
  same `ChatResult` interface.
- Deliberately NOT unifying the three wake/silence machines (device.py /
  local_voice.py / satellite) — mirror-don't-extract was chosen per milestone
  and re-litigating it isn't worth churning tested voice code. This milestone
  is the biggest copy only.
**Verify:** full suite green — the chat/approval/streaming tests already
exercise both paths; live-check one approval round-trip in the browser.

### P — GPU model swap + live reliability re-baseline (hardware-gated)
The binding constraint stays the model: 221s per tool round on CPU, unreliable
tool choice. Everything above is code; this one is the hardware fix Milestone G
deferred. When the RTX 3060 is installed:
- `ollama pull qwen2.5:14b-instruct` (12GB card) or `qwen2.5:7b-instruct`
  (8GB) per G's guidance; set `OLLAMA_MODEL` in Settings. Code unchanged.
- Re-measure a tool round (G measured 221s); record the new number here.
- Live-retest the historically flaky flows: read_page-vs-web_search choice
  (Phase 17's known issue), vision turns (`ollama pull llava` finally lands —
  unblocks Phase 16/22 for real), streaming-voice first-audio latency
  (Milestone K), and Milestone K's live-mic barge-in tuning
  (`bargein_threshold`).
- This also unblocks **Milestone D** (scene memory) — revisit its priority
  once real numbers exist.
**Verify:** "hey jarvis, what's the weather" answers in seconds, not minutes;
`read_page` is chosen when a URL is given.

**Partial (2026-07-19, CPU-doable half done on the Mac Mini):** addendum item
(2) is verified and shipped where it fits: litellm 1.92.0 passes
`response_format` json_schema through to Ollama's grammar-constrained `format`
(live-tested on qwen2.5:7b-instruct — schema-valid every time; plain
`json_object` breaks array outputs and must not be used), now wired into
`_categorize_transactions`. Live re-baseline on this machine
(`evals/run_evals.py`, i7-8700B): **17/21 (81%)** tool selection, avg **39s**
per tool round (6–105s). The flakiness class has flipped from llama3.1-era
over-calling to **under-calling** — "Is it going to rain this afternoon?",
"Turn off the living room lights", "Set the thermostat", "Note that I'm
allergic…" all answered in text instead of calling the tool. Items (1) model
guidance refresh and (3) STT swap remain for the GPU session; Milestone AM's
streaming-STT benchmark is parked with numbers (see AM).

**Addendum (2026-07-11, from the second external-comparison review):** fold
three more items into the same GPU session: (1) **refresh the target-model
guidance** — the qwen2.5:14b pick above predates 2026; evaluate qwen3 (the
installed family, native tool template in Ollama's new engine) and gemma4:e4b
(April 2026, built-in tool calling + vision — could replace the text model
AND llava in one) before pulling anything. (2) **Structured outputs** —
Ollama now supports JSON-schema-constrained generation and a template-aware
tool-call parser; verify LiteLLM passes `format` through and re-test the
HANDOFF.md tool-call flakiness classes against it. (3) **STT swap
evaluation** — benchmark Moonshine (245M, ~107ms streaming latency,
near-zero silence hallucination — the exact class Milestone X's RMS guard
works around) and NVIDIA Parakeet TDT against faster-whisper;
`voice.transcribe_pcm` is the single choke point, so a swap is contained.

### Q — Frontend test coverage for the device-protocol logic — DONE
`page.tsx` (791 lines) holds real protocol invariants — the speak queue,
`playback_done` timing (only after queue drain + `speak_done` seen),
`stop_playback` cleanup (manual `onended` since `pause()` never fires it),
approval `via: http|device` routing — with zero tests. The backend suite
can't catch a browser-side regression there; it's where the next subtle bug
most likely lives.
- Extract the device-socket/speak-queue state machine out of the component
  into a plain TS module (constructor takes send/play callbacks — no DOM, no
  React), leaving `page.tsx` as wiring. This is the first frontend refactor;
  keep it surgical.
- Add `vitest` (first frontend test dep — deliberate scope break from the
  backend-only Phase 14 decision, confined to pure logic) covering: chunk
  queueing order, playback_done fires once after drain+speak_done,
  stop_playback discards the queue and suppresses playback_done, reconnect
  resets state.
- No component/snapshot/visual tests — pure logic only.
**Verify:** new tests green; live smoke of streamed voice + barge-in in the
browser confirms no behavior change.

## Queued milestones R–V (added 2026-07-10, from a full-project gap review)

A gap review after Q found one real security hole (R, now fixed) plus four
smaller hardening/robustness items. R, T, S, U, and V-item-1 are done. All
code work from the review is complete; only **V item 2** (a manual on-machine
installer rebuild) and hardware-gated **P** remain.

### R — Block remote `run_task` launch — DONE
`run_task` was `requires_approval=True` but not `remote_blocked`, and its
sub-agent loop (`_autonomous_task_loop`) offers ungated read/exfiltration
tools (`read_file`/`search_files`/`get_clipboard`/`screenshot`) with no remote
context — so a remote token-holder approving a `run_task` bypassed the J/L
remote blocks and could exfiltrate local files to the remote browser via the
`task_result`. Fixed by `remote_blocked=True` on `run_task`'s `ToolDef`: a
background task loses the request's remote context, so launch is the only
correct gate, and the existing choke points refuse it before the approval
branch (no `_PENDING`, `blocked-remote` audit entry). Local launch unchanged.
Committed 2026-07-10; full suite **151 passed**. Write-up in `docs/security.md`.

### T — Security-invariant tests over the tool-gating paths — DONE
`tools/` and per-tool gating enforcement had zero automated coverage; R was
exactly the class that slips through when tool-level behavior isn't tested.
Not about testing network calls — pin the invariants that relied on reading
code. Shipped `tests/test_tool_gating.py` (pure logic, fake LLM): parametrized
over the live sets (`_REMOTE_BLOCKED`/`_APPROVAL_REQUIRED`) — every
remote-blocked tool refused on a remote turn (no `_PENDING`, `blocked-remote`
audit), every approval-required tool pauses on a local turn — plus a by-name
`_MUST_BLOCK_REMOTE` floor set (parametrization can't catch a tool *leaving*
the set) and the coupled R guard (the sub-agent loop is unrestricted, so
`run_task` must be remote-blocked). Verified both new guards fail when R's flag
is reverted, nothing else. Committed 2026-07-10; full suite **183 passed** (32
new). Write-up in `docs/testing.md`.

### S — Bound the `_PENDING` approval store — DONE
`_PENDING` was only `.pop()`ed on explicit approve/deny, so an unanswered
approval (browser closed after a `/chat/stream` approval event, `/device`
dropped mid-prompt) leaked its `_ChatState` forever and stayed resolvable
indefinitely. Fixed two ways, no background loop: (1) lazy TTL —
`_PendingApproval.created_at` + `_add_pending()` evicts entries older than
`_PENDING_TTL_SECONDS` (30 min) on each insert, and `resolve_approval` also
rejects a past-TTL entry even if unswept; (2) `agent.discard_pending()` called
in `device.py handle`'s finally on disconnect. Tests: `discard_pending`
idempotency, expired-rejected-on-resolve, new-approval-evicts-backdated
(`test_agent_approval.py`), device-disconnect-drops-pending (`test_device.py`).
Committed 2026-07-10; full suite **187 passed**. Write-up in `docs/agent.md`.

### U — Fix the screenshot-round tool-instruction residue — DONE
The screenshot branch (`_append_tool_result`) dropped `tools`/`tool_choice`
for the round that sees the image but left `messages[0]` carrying full
`_TOOL_INSTRUCTIONS`, which primes llava to emit tool-call-shaped JSON instead
of describing the screenshot. Fixed by stripping the instructions block from
the existing system message in place (`replace("\n\n" + _TOOL_INSTRUCTIONS,
"")`) — a string strip, not `_build_system_prompt(include_tools=False)`,
because `_append_tool_result` is sync and the instructions are a discrete
`"\n\n"`-joined block. `test_agent_screenshot.py` extended: the vision round's
system message no longer contains the tool instructions while the persona
prompt remains. Committed 2026-07-10; full suite **187 passed**. Full
behavioral confirmation (llava describing vs hallucinating) still needs
`ollama pull llava` — folded into P. Write-up in `docs/agent.md`.

**Follow-up, live-verified (2026-07-20):** with llava now pulled, ran the
actual vision round against the real model (bypassing the LLM's tool choice,
same convention as HANDOFF.md's direct-tool-testing). This milestone's fix
holds — no more hallucinated tool-call JSON — but with the persona prompt
still attached and no mention of vision, llava reliably **deflected**
instead ("I don't have the capability to view images"), reproduced twice.
With a minimal system prompt the same model accurately described the same
screenshot in detail, isolating the cause to the persona prompt overwhelming
a small vision model rather than the tool-instructions residue this
milestone already fixed. Fixed by a new one-line `_VISION_NOTE` ("You can
see images attached to this conversation — describe what's actually in
them.") appended only to vision rounds — `_build_system_prompt`'s new
`vision` param for `chat()`'s image-upload path, and a direct append in
`_append_tool_result`'s screenshot branch — leaving the protected persona
text itself untouched. Re-ran the same live check after the fix: llava now
accurately describes the real screenshot content. `test_agent_chat.py` and
`test_agent_screenshot.py` extended to assert the note is present; full
suite 472 passed.

### V — De-brittle the packaging (two independent items)
1. **Hardcoded `.env` path — DONE.** `config.py` and `voice.py` shared the
   fixed `C:\Users\dudle\Projects\jarvis` fallback for frozen builds. Extracted
   to one `config.install_root()` helper used by both: dev = `backend/`'s
   parent (unchanged, byte-for-byte); frozen = `JARVIS_HOME` env var if set,
   else `_DEFAULT_INSTALL_ROOT` fallback — so a moved/renamed install needs no
   code edit, the existing build still works with no env var. `voice.py` drops
   its own `sys`/frozen block and imports the helper. Tests: `test_config.py`
   (dev path, frozen+JARVIS_HOME, frozen fallback). Committed 2026-07-10; full
   suite **190 passed**. Write-up in `docs/desktop.md`.
2. **Stale Electron installer** (HANDOFF loose end, STILL QUEUED): rebuild the
   PyInstaller sidecar with the full documented `--collect-all` set **plus** the
   Milestone J `pyotp`/`qrcode` smoke check, evaluate excluding torch/image-gen
   to cut bundle size, rebuild the NSIS installer, smoke-test the exe. Manual
   rebuild-and-verify on the target machine, not a code change — the last
   non-hardware-gated item, but hands-on-machine rather than code.
**Verify:** item 1 (done) — `test_config.py` proves `JARVIS_HOME` resolves the
root from a moved folder; item 2 — the frozen exe reaches uvicorn startup,
installer launches.

## Queued milestones W–AB (added 2026-07-10, from external-comparison gap review)

A comparison against peer projects (Leon, Khoj, Agent Zero, Home Assistant's
voice stack, QwenPaw/OpenClaw-class assistants) found six capability gaps worth
closing. Jarvis already covers the 2026 "table stakes" (real actions, persistent
memory, proactivity, self-hosted, voice); these are the genuine deltas. Proposed,
not committed — the user green-lights each. Recommended order as written:
**W–Z are buildable today on CPU; AA and AB wait for Milestone P (GPU)** — both
add tool/model load the current CPU setup can't carry. Deliberately NOT adopted
from peers: plugin marketplaces, multi-agent collaboration, multi-user support,
learning loops — all conflict with the What-NOT-to-do rules for no single-user
benefit.

### W — Telegram bridge (message Jarvis from any device)
The single biggest gap vs. every peer: no two-way messaging channel. The PWA
works, but a chat app is the natural phone interface. Telegram over Discord:
long polling means **outbound-only** connections — the localhost-only bind and
single-ingress rules stay intact (same posture as cloudflared), no webhook, no
new endpoint.

**Strategic upgrade (2026-07-10, from a peer-architecture review):** this is
also the security-improving remote transport, not just an extra channel.
OpenClaw's gateway model — the mature multi-channel pattern — explicitly avoids
exposing the assistant to the public internet at all; messaging platforms'
infrastructure does the delivery over outbound connections only. Once W works,
the Cloudflare Tunnel (JWT password as the only gate in front of a
shell-capable backend — the risk Milestone C accepted and J/L/R keep
hardening) can become **optional**: Telegram for day-to-day remote use, tunnel
kept for when the full HUD UI is wanted on the phone. That reframing is why W
is first in the W–AB order.
- New `backend/telegram.py`: a lifespan long-poll loop (gated by
  `TELEGRAM_BOT_TOKEN` in Settings, idle-until-configured like HA). Incoming
  message → `agent.chat()` → reply via `sendMessage`.
- **Security:** hard allowlist on `TELEGRAM_CHAT_ID` (single user); treat the
  bridge as a **remote origin** — `_REMOTE_BLOCKED` applies exactly as for
  tunnel requests, and approval-gated tools follow the speaker-only pattern
  (description folded into the reply, auto-denied) unless/until an
  inline-keyboard approve/deny is added as a follow-up.
- Subscribe to `events.publish()` so reminders/briefings/task results push to
  Telegram too (display-capable device semantics).
- Tests: fake Telegram API (httpx mock), allowlist rejection, remote-blocked
  tool refused via the bridge.
**Verify:** text the bot from the phone → answer arrives; a shell-tool request
via Telegram is refused + audited; a due reminder pushes to Telegram.

**Done (2026-07-10)** — built as specced: `backend/telegram.py` (long-poll
lifespan loop, `_api` single HTTP choke point mirroring `tools/github.py`),
`origin="telegram"` with `remote=True`, chat-id allowlist with an onboarding
hint when unset, speaker-only-style approval auto-deny, `_EventForwarder`
duck-typing the `events.publish` websocket interface for deliverables, replies
split at Telegram's 4,096-char cap. `tests/test_telegram.py` (9 tests, pure
logic). Live end-to-end (a real @BotFather bot + phone) deferred until the
user creates the bot — same posture as Milestone H's pending HA instance.
Write-up: docs/remote-access.md.

### X — Voice follow-up window (no wake word for follow-ups)
HA satellites support natural multi-turn follow-ups; Jarvis requires "hey
jarvis" per exchange. After a spoken reply finishes (`playback_done` + decay
tail), re-enter command capture directly for a short window instead of dropping
back to wake-word listening.
- Config: `FOLLOWUP_WINDOW_SECONDS` (0 = off, default off per the OFF-loop
  precedent), Settings-editable.
- Mirror the change in all three wake/silence machines (`device.py`,
  `local_voice.py`, `satellite/`) — the mirror-don't-extract decision stands.
- An empty/silent window (RMS silence with no speech, or empty transcript)
  exits back to wake-word listening; barge-in behavior (Milestone K) unchanged.
- Half-duplex still holds: the window opens only after playback fully ends.
**Verify:** "hey jarvis, what time is it" → answer → "and the weather?" spoken
without the wake word gets answered; staying silent returns to listening.

**Done (2026-07-10)** — one deviation from the sketch: only TWO machines needed
code (device.py + local_voice.py) — the satellite and browser have no machine
of their own (device.py's server-side one IS theirs), so they inherit the
window with zero client changes; on the wire, followup still reports
"listening". Implemented as a new `followup` mode: first voiced frame (RMS ≥
silence_rms_threshold) starts capture directly — which also means silence is
never transcribed, sidestepping Whisper's "Thank you." hallucination. No window
after empty transcripts, failures, playback timeouts, or barge-in. 3 new tests
in test_device.py; full suite **202 passed**. Live-mic tuning folds into P's
session like K's. Write-up: docs/voice.md.

### Y — Voice timers ("set a 5-minute timer")
Table stakes for a voice assistant (HA ships it out of the box). Reminders
almost cover it, but a timer wants second-level precision and a chime, not a
notification row.
- Tools: `set_timer(duration, label)`, `cancel_timer`, `list_timers` — ungated,
  memory-tier; one `ToolDef` each + a `timers` entry in `_TOOL_GROUPS`.
- In-process `asyncio.Task` per timer (no DB — a timer that doesn't survive a
  restart is acceptable, same trade-off as `_PENDING`); fires a `timer_done`
  event through `events.publish()`.
- Speaker devices play a chime/spoken "timer done" via the existing `speak`
  path; the frontend shows a countdown pill.
**Verify:** "hey jarvis, set a 2-minute timer" → spoken confirmation → chime
plus notification at zero; cancel works mid-countdown.

**Done (2026-07-11)** — built as specced, together with AJ (shared event→speak
path): `backend/tools/timers.py` (in-process `asyncio.Task` per timer, no DB;
`timer_set`/`timer_done`/`timer_cancelled` through `events.publish()`), three
ToolDefs + a `timers` keyword group, Telegram gets a one-line `timer_done`
ping, and the HUD renders live countdown pills from `timer_set` events (1 Hz
tick, cleared on done/cancelled; `timer_done` also raises a notification and a
chat line). The spoken chime IS an AJ announcement — no separate chime path.
`tests/test_timers.py` (5 tests). Write-up: docs/tools.md.

### Z — Recurring scheduled tasks (cron for run_task)
Briefings are fixed-shape and reminders are one-shot; there's no "every Friday,
summarize my week's spending." A schedule that launches a `run_task` prompt on
a cadence closes the gap Khoj's automations fill.
- New `scheduled_tasks` table (`id, prompt, schedule, next_run_at, enabled`);
  schedule as simple recurrence (daily/weekly@time), not full cron syntax.
- A lifespan loop (pattern: `_briefing_loop`) launches due schedules through
  the existing `run_task` machinery; results arrive as `task_result` events.
- Creation via chat tool `schedule_task` — **approval-gated and remote-blocked**
  (it mints future autonomous runs, so it inherits `run_task`'s R-milestone
  posture); manage/delete from Settings.
**Verify:** create a schedule 2 minutes out → task runs, result event arrives;
disabled schedule doesn't fire; remote creation refused.

**Done (2026-07-11)** — built as specced: `backend/schedules.py` +
`scheduled_tasks` table; recurrence is `daily@HH:MM` / `weekly@day@HH:MM`
(not cron), `next_run_at` precomputed in the reminders.fire_at ISO
convention. The always-on lifespan loop (no config flag — no rows means one
SELECT per 60s tick) advances `next_run_at` BEFORE launching, so a crash
can't double-fire. Launches go through `agent.launch_task()` (extracted from
the run_task inline branch), inheriting the autonomous loop's full posture —
ungated tools only, timeout, taint refuse-mode, results as `task_result`
events. `schedule_task` tool is approval-gated + remote-blocked (R posture,
pinned in the `_MUST_BLOCK_REMOTE` floor); management is Settings-only via
`schedules_api.py` (list/pause/resume/delete). `tests/test_schedules.py`
(10 tests). Write-up: docs/memory.md.

### AA — MCP client (post-P; integrations without writing wrappers)
Every peer assistant now speaks Model Context Protocol; each Jarvis integration
is a hand-written `tools/*.py`. An MCP client maps external servers' tools into
the registry — thousands of integrations for free. **GPU-gated by choice:** more
offered tools makes the CPU model's tool choice worse, so this lands after P.
- `mcp` Python SDK; servers declared in Settings (name + stdio command or URL).
- On startup, connect + list tools, register each as a dynamic `ToolDef` in a
  per-server group (Milestone G gating keeps them out of unrelated turns).
- **Safe defaults:** MCP tools are approval-gated AND remote-blocked unless
  explicitly whitelisted per-server in Settings. Idle until configured.
**Verify:** add a reference MCP server → its tools appear and work via chat
with approval prompts; removing the server removes the tools.

### AB — Semantic memory (embeddings over notes/docs/scenes, post-P)
Keyword search (Phase 23 precedent) hits its ceiling on "what did that PDF say
about X" and on Milestone D's scene descriptions. Khoj's core value is exactly
this. Keep the no-heavy-deps rule: local embeddings + SQLite, no vector-DB
service.
- Embeddings via Ollama (`nomic-embed-text` — small, runs acceptably even on
  CPU) through the existing LiteLLM/Ollama plumbing; vectors in `sqlite-vec`
  (a SQLite extension — one file stays the source of truth, Milestone I backups
  still cover everything; note the PyInstaller `--collect-all` implication).
- Index notes, facts, `read_document` targets, and scene-memory descriptions;
  upgrade `search_files`/future `search_scene_memory` to hybrid keyword+vector.
- This is also the enabler that makes Milestone D (scene memory) actually
  answer "where did I leave my keys?" — revisit D's priority when this lands.
**Verify:** ask about a document's content using words that don't appear in it
verbatim → correct file found; keyword search still works unchanged.

**Done (2026-07-12)** — built on CPU (nomic-embed-text runs acceptably;
pulled-and-smoked live on this machine). **One deliberate deviation from the
sketch: no sqlite-vec.** At single-user scale (notes/facts/docs = hundreds of
vectors) a numpy brute-force cosine is ~1ms, so a native ANN extension — and its
PyInstaller-bundle babysitting — buys nothing; `backend/embeddings.py`
(litellm/Ollama `aembedding` + cosine `rank`) + `backend/semantic.py` store
vectors as float32 BLOBs in a `semantic_memory` table keyed `(kind, ref)` in the
one SQLite file (Milestone I backups still cover it). Notes and facts index on
write (guarded hooks in memory.py), documents index on `read_document`, and a
`recall_memory` core tool searches all three by meaning. `SEMANTIC_MEMORY_ENABLED`
(off by default — needs the model pulled; enabling backfills existing notes/facts
at startup, idempotently). Everything degrades to a no-op when the flag is off or
the model is missing, so keyword search is unchanged. `embedding_model` is pulled
through the existing Ollama installer. `tests\test_semantic.py` (11 model-free
tests over a fake embedder). **Deferred (noted): hybridizing `search_files`**
(the keyword path is untouched) and scene-memory indexing (waits on D). This also
unblocks D's "where did I leave my keys?" — revisit D's priority now.

### AC — Onboarding overhaul (added 2026-07-10, user request)
Phase 41's wizard covers config editing; this makes first-run (and adding any
integration later) guided, validated, and confidence-inspiring instead of
"paste values and hope". Buildable on CPU, no new deps beyond what exists.
- **Guided brain choice:** a "pick your model" step — Claude API (paste key →
  live-validated with a 1-token test call → model dropdown incl.
  `claude-sonnet-5`/`claude-haiku-4-5`; make the Claude model a proper
  `ANTHROPIC_MODEL` settings field like `OLLAMA_MODEL`) vs local Ollama
  (detect install, pull with progress — partly exists). Ends with a live
  round-trip ("say hello to Jarvis") so the user SEES it working.
- **Test buttons everywhere:** each integration section (Gmail, Home
  Assistant, GitHub, Spotify, Discord, Telegram) gets a "Test" action hitting
  a new `/setup/test/{integration}` endpoint that makes one cheap real call
  and reports pass/fail with the actual error — no more silent misconfig.
- **Guided Telegram pairing:** paste bot token → backend polls getUpdates →
  "now message your bot" → first sender's chat id auto-fills
  `TELEGRAM_CHAT_ID` (removes the copy-the-id-from-the-hint step).
- **Voice check step:** input/output device pickers with a live mic level
  meter, a TTS test playback button, and a wake-word test ("say hey jarvis" →
  detection score shown) so voice tuning stops being .env guesswork.
- **Security step:** first run forces rotating the default password before
  anything else and offers 2FA enrollment inline (both flows exist — J).
- **Setup health panel:** a persistent Settings section listing every
  integration as configured/untested/failing (reusing the test endpoints), so
  post-onboarding drift is visible at a glance.
- Skippable at every step, resumable later; nothing blocks core chat except
  the password rotation.
**Verify:** fresh `.env` → wizard reaches a working chat (either provider)
without editing files by hand; every Test button correctly flags a bad
credential; Telegram pairing fills the chat id automatically.

**Done (2026-07-11)** — built as specced: `POST /setup/test/{integration}`
(7 testers, one cheap real call each, `{ok, detail}` with the actual error);
`anthropic_model` Settings field + dropdown (sonnet-4-6 default, sonnet-5 /
opus-4-8 / haiku-4-5) read by `agent._resolve_model`; brain step "Save & test"
= 1-token live round-trip; guided Telegram pairing (`/setup/telegram/pair`
job: skips backlog, first message's chat id → TELEGRAM_CHAT_ID); voice step
with sounddevice pickers (`GET /setup/voice/devices`), speaker test via
`/voice/speak`, and a `voice_check` job (4s record → peak RMS + wake-word
score vs the thresholds); Security step's Skip hidden while
`needs_onboarding`; Settings "Setup health" panel (configured pill + Test per
integration, `/setup/status` gained `telegram`). Wizard is now 7 steps
(Security/Brain/Email/GitHub/Spotify/Telegram/Voice), all skippable except
forced first-run security. +7 tests in test_setup_api.py. Write-up:
docs/settings.md.

### AD — One-file setup.exe (added 2026-07-10, user request; OpenClaw-style)
Steal OpenClaw's install shape: one artifact → verify/install runtime deps →
install the app → register the always-on piece → land directly in onboarding.
(Their `install.sh` checks Node, npm-installs, then launches `onboard
--install-daemon`; `OPENCLAW_HOME` picks the root — Jarvis's `JARVIS_HOME`
from V already mirrors that.) Jarvis has the parts; this welds them into ONE
path. **Absorbs V item 2** (the stale-installer rebuild becomes step one).
**Depends on AC** (the wizard the installer lands in).
1. **Rebuild the base installer** (= V item 2): PyInstaller sidecar with the
   full `--collect-all` set (+ sounddevice, pyotp/qrcode smoke), evaluate
   excluding torch/image-gen for size, electron-builder NSIS.
2. **First-run dependency step, in-app:** on launch with missing pieces, the
   wizard's brain step handles them — Ollama: detect → offer download/install
   → pull model with progress (installer/downloader plumbing from Phase 41
   exists); Claude API path skips Ollama entirely. Voice models
   (whisper/Kokoro/wakeword) download on first use with progress instead of
   manual scripts — no more README setup commands.
3. **Autostart by default:** the NSIS install registers the tray app to run
   at login (Phase 13 mechanics), so "installed = always on", like OpenClaw's
   daemon step.
4. **Land in AC's wizard** on first launch — password rotation → brain choice
   → live round-trip → optional integrations.
5. **Distribution:** a `desktop/build-installer.ps1` one-command build; the
   signed-artifact/`install.ps1`-one-liner question deferred (repo is
   private; a GitHub Release on it still needs auth — revisit if Jarvis is
   ever shared).
**Verify:** on a machine (or clean user profile) with nothing preinstalled:
run `Jarvis Setup.exe` → reboot → Jarvis is in the tray → first window is the
wizard → finish it → working chat + voice, having never touched a terminal.

**Done (2026-07-11)** — `desktop/build-installer.ps1` is the one-command
build: deps → PyInstaller with the full `--collect-all` set (kokoro chain,
language_tags/csvw/segments, sounddevice) → frozen-exe smoke test (must serve
`/health` within 120s on a scratch port — `run_packaged.py` now reads
`settings.app_port`, still localhost-only; module imports incl. pyotp/qrcode
all run before uvicorn, so the probe proves the bundle) → frontend export →
electron-builder NSIS. **torch/diffusers excluded by default** (image_gen
lazy-imports and degrades to its "not installed" message): exe 266MB and
installer 342MB, down from 440/518 — `-IncludeImageGen` opts back in.
`runAfterFinish: true` pinned in package.json: install → app launches →
`setLoginItemSettings` registers autostart (Phase 13) → login lands in AC's
wizard while default credentials are active. V item 2 absorbed (built and
smoke-tested on this machine 2026-07-11). Clean-profile end-to-end run
remains the outstanding live check. Write-up: docs/desktop.md.

## Queued milestones AE–AJ (added 2026-07-11, from a second external-comparison review)

A second landscape review (OpenClaw's heartbeat/skills patterns, Hermes
Agent's curator, Letta's sleep-time memory work, Home Assistant's 2026 voice
releases, and the 2026 agent-efficiency/security literature) confirmed
Jarvis's architecture already matches what won in 2026 — single process,
SQLite, outbound-only remote transports, gated messaging egress — and found
six genuine deltas, queued below. Three more items were folded into
Milestone P's addendum (model-guidance refresh, structured outputs, STT swap
evaluation). Recommended order: **AE and AI are small and buildable today; AF
and AG are CPU-friendly (idle-time work doesn't care about slow rounds); AJ
lands naturally alongside Y; AH waits for AB's retrieval.** Deliberately NOT
adopted, again: multi-agent orchestration frameworks (4–15× token cost for no
single-user benefit), plugin marketplaces, visual workflow builders, external
vector DBs — same What-NOT-to-do reasoning as the W–AB review.

### AE — Ollama efficiency quick wins (keep_alive + cache-stable prompt)
Two one-line-class latency fixes for the CPU reality:
1. **`keep_alive`:** nothing in the backend sets it, so Ollama unloads the
   model after 5 idle minutes and the next turn pays the full multi-GB reload
   on top of the already-slow round. Pass `keep_alive=-1` (or hours) through
   the LiteLLM Ollama calls — an always-on assistant always wants the model
   resident.
2. **Prompt-cache-stable system prompt:** `_build_system_prompt` inserts a
   second-resolution timestamp BEFORE facts and summary, so Ollama's
   KV/prefix cache is invalidated past that point every turn and re-ingests
   facts + summary + history. Move the date/time block to the END of the
   system prompt and round it to the minute; the stable bulk (persona, tool
   instructions, facts, summary) stays cacheable. Position doesn't affect
   the model's ability to resolve relative dates (Phase 9's requirement).
**Verify:** the turn after >5 min idle no longer pays a model reload (watch
`ollama ps` / round latency); Ollama's reported `prompt_eval_count` drops on
consecutive turns instead of re-processing the whole prompt.

**Done (2026-07-11)** — `_OLLAMA_KEEP_ALIVE = -1` added at all seven Ollama
call sites alongside the existing `think=False`; verified the kwarg survives
litellm's `get_optional_params` into the request body. `_build_system_prompt`
now appends the timestamp last at minute resolution (Milestone U's
`_TOOL_INSTRUCTIONS` strip unaffected — the block still directly follows the
persona). Write-up: docs/agent.md. Live cache-hit measurement
(`prompt_eval_count` across consecutive turns) folds into P's session.

### AF — Sleep-time memory consolidation (Letta pattern)
`_maybe_summarize` runs inline on the chat hot path and facts are append-only
— nothing ever cleans up. Letta's "sleep-time compute" moves memory work to
idle time, which is ideal for this CPU: an idle-time round taking minutes
costs nothing. A lifespan loop (pattern: `_briefing_loop`, off by default per
the OFF-loop precedent) that, after N minutes of no chat activity, runs plain
no-tools completion passes (the `_maybe_summarize` trick) to:
- consolidate/dedupe facts — merge near-duplicates, flag stale ones, with a
  conservative bias: never silently delete (retire/log instead);
- rewrite the rolling summary for coherence (today it only ever appends);
- extract facts the user stated in conversation but never explicitly asked
  to save.
SQLite stays the source of truth; `export_memory_md` stays the window.
**Verify:** seed near-duplicate facts + a rambling summary → one idle pass
merges and rewrites them; a fact stated in chat but never saved appears after
the pass; no pass ever runs while a chat turn is active.

**Done (2026-07-11)** — new `backend/sleep_memory.py` (three no-tools passes)
+ `agent.touch_activity()`/`last_activity()` monotonic clock (touched at
stream_chat entry, every round, resolve_approval, and autonomous-task rounds
— so in-flight work counts as activity and `run_pass` re-checks idleness
between sub-passes). Conservative guards enforced in code: suspicious-shrink
rejection on facts, no-balloon guard on the summary rewrite (cursor never
moves), existing fact keys never overwritten, extraction cursor persisted in
a new `sleep_state` table and advanced after every attempt (never re-mine).
Every change audited (`memory_consolidation`/`summary_rewrite`/
`fact_extraction`, origin `background`). In-process fingerprints stop
unchanged inputs (or a failing prompt) from re-paying completions.
`SLEEP_MEMORY_ENABLED` (off) + `SLEEP_MEMORY_IDLE_MINUTES` (30) in Settings.
`tests/test_sleep_memory.py` (8 tests). Write-up: docs/memory.md.

### AG — Heartbeat loop (open-ended proactivity, OpenClaw pattern)
Distinct from Z (cron for FIXED prompts): a periodic agent turn that reads a
small standing checklist and decides for itself whether anything needs
attention — OpenClaw's signature pattern (heartbeat prompt → the agent either
messages the user or answers a sentinel that is silently dropped).
- A lifespan loop (off by default: `HEARTBEAT_ENABLED` +
  `HEARTBEAT_INTERVAL_MINUTES`) runs `agent.chat()` with a reserved prompt:
  the user-editable checklist (a dedicated note or small table) plus "reply
  HEARTBEAT_OK if nothing needs attention".
- Non-OK replies publish through `events.publish()` (alert-type event →
  display devices + Telegram); OK replies are dropped without a history row
  so heartbeats never pollute the conversation.
- Tool access: the ungated-only subset (`run_task`'s sub-agent precedent) —
  a heartbeat must never sit blocked on an approval prompt.
- If Z lands first, consider building AG as a reserved Z schedule instead of
  a second loop — one scheduling mechanism, two uses.
**Verify:** checklist says "warn me if disk space is low" + a nearly-full
disk → an unprompted alert arrives (Telegram + HUD); healthy state →
silence and no history rows.

**Done (2026-07-11)** — new `backend/heartbeat.py`. Deviations from the
sketch, both simplifications: the checklist is a normal NOTE titled
"heartbeat checklist" (chat-editable via existing note tools, no new table),
and alerts ride the monitor precedent (due-now reminder + `events.notify()` —
already reaches HUD/devices/Telegram) instead of a new alert event type. The
turn is a dedicated mini tool loop (never `agent.chat()`, so zero history
rows): ungated tools only, gated hallucinations refused, AI's taint gate in
refuse mode, round exhaustion = OK (never alert on uncertainty). Sentinel
checked by containment. Deliberately does NOT touch the AF activity clock (a
heartbeat ≤ the idle threshold would starve sleep-memory passes).
`HEARTBEAT_ENABLED` (off) + `HEARTBEAT_INTERVAL_MINUTES` (30, live) in
Settings. `tests/test_heartbeat.py` (7 tests). Write-up: docs/memory.md.

### AH — Skills library (markdown procedural memory, post-AB)
OpenClaw (AgentSkills folders) and Hermes (curator-maintained skill library,
agents writing 8–12 reusable skills/month from routine work) both converged
on skills-as-markdown: procedural knowledge ("how I like my weekly summary",
"steps to file rent") as plain files the agent reads on demand and WRITES
itself after completing a novel multi-step task. This is NOT the banned
plugin framework — it's files + two tools + a system-prompt line.
- A user-visible `skills/` directory (inspectable, hand-editable);
  `list_skills`/`read_skill`/`write_skill` tools — `write_skill`
  approval-gated (the agent rewriting its own instructions is a mutation
  worth a look).
- A system-prompt line lists skill titles so the model knows what exists;
  AB's embeddings make retrieval semantic once the library grows.
- Self-authoring: after a successful `run_task`, offer to save the recipe as
  a skill — explicitly, never silently.
**Depends on AB** for retrieval at scale; a small library works with just
titles-in-prompt before that.
**Verify:** save a skill describing a custom weekly-summary format → "do my
weekly summary" follows it; the agent completes a novel task → offers to
save a skill → the file appears and reads cleanly.

**Done (2026-07-12)** — built as specced, pulled forward off AB (titles-in-
prompt needs no embeddings): `backend/skills.py` — one .md file per skill in a
user-visible, gitignored `skills/` dir at the install root, first non-empty
line as the "when to use this" description. Three tools: `read_skill` (core,
always offered — the model loads a matching skill's steps) and `list_skills` +
`write_skill` in a keyword-gated `skills` group. `write_skill` is
approval-gated AND remote-blocked — its first line is injected into every
system prompt via `skills_prompt_section()`, so remote authoring would be a
persistent prompt-injection vector (reasoned like write_file). `_slug()`
blocks path traversal and keeps read_skill(name) matching what list_skills
reported. The prompt section sits behind `include_tools` and is stable across
turns so it stays in Ollama's prompt cache (Milestone AE), only changing when
a skill is added or edited. Self-authoring stays a request-time offer, not
silent. `tests\test_skills.py` (11 tests: round-trip, unslugged read, update,
prompt section, heading strip, missing/empty/invalid, slug traversal, registry
gating, keyword group). Full suite **317 passed**.

### AI — Close the read_page exfiltration vector (lethal-trifecta leg 3)
2026 consensus (Willison's "lethal trifecta", now the industry framing):
private data + untrusted content + an egress channel = exfiltration. Jarvis
gates every MESSAGING egress (send_email, discord_send, browser_*) — ahead
of most peers — but `read_page` is core, ungated, and fetches arbitrary
URLs: injected text in an email or web page can say "fetch
https://evil.com/?d=<saved facts>" and the facts sit in every system prompt.
`web_search` leaks via query strings the same way, milder.
- **Taint flag on `_ChatState`:** set when any untrusted-content tool result
  (`read_page`, `web_search`, `read_email`, `browser_get_text`) enters the
  turn; while set, further `read_page`/`web_search` calls require approval,
  with the description showing the full URL/query. Clean turns stay
  frictionless — the gate only appears once untrusted text could have
  injected the instruction.
- `_autonomous_task_loop` gets the same taint tracking with
  refuse-instead-of-pause (background tasks can't prompt) — it offers
  ungated `web_search` alongside local reads today.
- Taint dies with `_ChatState` (per-turn); taint-gated approvals get audit
  entries.
- Documented residual risk: the FIRST untrusted fetch in a turn is ungated
  by design — nothing untrusted has entered yet.
**Verify:** plain "read this page" flows unchanged; a turn that read an
email and then tries to fetch a URL pauses for approval showing the URL;
`test_tool_gating.py` grows taint-path invariants.

**Done (2026-07-11)** — built as specced: `untrusted_source`/`taint_gated`
ToolDef flags → derived `_UNTRUSTED_SOURCES`/`_TAINT_GATED` sets;
`_ChatState.tainted` set in `_append_tool_result` (the single result funnel);
both interactive choke points extend the approval branch; the task loop
refuses with a `blocked-taint` audit entry. Extras beyond the sketch: a
`taint_tool_restrictions` toggle (default ON, per-request, Settings →
Security — J's precedent, escape hatch for the chained-web_search friction),
new read_page/web_search describers surfacing the URL/query in approvals AND
`_audit_detail` (so every fetch/search audit row records it), and zero
device.py changes needed (speaker auto-deny keys off approval events).
`test_tool_gating.py` +7 (floor sets, clean-turn ungated, gate+deny+audit,
approve, taint-dies-with-turn, toggle-off, task-loop refusal). Full suite
**209 passed**; frontend export rebuilt. Write-up: docs/security.md.

### AJ — Spoken proactive announcements (speaker devices stop being mute)
Home Assistant's 2026 releases added assistant-INITIATED conversation;
Jarvis's deliverable events (reminders/briefings/task results) reach display
devices and Telegram, but speaker-only satellites stay silent.
- Route deliverable events to speaker-capable devices as synthesized `speak`
  pushes — `voice.synthesize` → the existing speak/`playback_done` machinery,
  half-duplex respected: never interrupt an in-flight exchange, queue until
  idle.
- Config: `ANNOUNCE_ENABLED` (off by default, per the OFF-loop precedent);
  per-event-type refinement only if actually wanted later.
- Lands naturally with Y's timer chime (same event→speak path) — build
  together if Y is next.
**Verify:** a due reminder speaks aloud on an idle satellite; an announcement
never barges into an active voice exchange; toggle off restores silence.

**Done (2026-07-11)** — built as specced, together with Y: a `_Announcer`
duck-types the `events.publish` subscriber interface (telegram's
`_EventForwarder` precedent) and is subscribed at the `/device` handshake for
speaker-capable connections when `ANNOUNCE_ENABLED` — decided at handshake,
not per event, so a subscribed-but-off announcer can never mark rows delivered
while silently eating them. Events render to one spoken line
(`_announcement_text`, unknown types skipped) and queue on the connection;
`_kick_announcements` plays them only when truly idle (`not busy` and
`mode == "listening"`) — the queue drains one at a time via the normal
speak/`playback_done` → `_set_idle` cycle, and the follow-up-window close is
also a drain point. Zero client changes: unprompted `speak` chunks play like
reply audio. 3 new tests in test_device.py. Write-up: docs/device-protocol.md.

## Queued milestones AK–AM (added 2026-07-11, from a third external-comparison review)

A third architecture pass, this time against the harnesses themselves rather
than feature lists: OpenClaw's gateway docs (sessions, nodes, device pairing,
webhooks, canvas), the Claude Agent SDK (hooks, subagents, skills, sessions,
compaction), HumanLayer's 12-factor agents, Home Assistant's 2026 voice stack
(on-device microWakeWord, the 2026.3 companion-app satellite), Letta's memory
blocks, and the 2026 local-voice latency literature (streaming faster-whisper,
VAD endpointing). The striking result: **the field has converged on Jarvis's
shape** — local gateway + agentic loop + skills + persistent memory + heartbeat
is now openly called "the blueprint for personal AI agents". Most of what these
harnesses have, Jarvis has (often test-pinned where they rely on convention).
Three genuine deltas remain. Proposed, not committed — the user green-lights
each. Recommended order as written; AK and AL are buildable now, AM is
measure-first and folds naturally into P's session.

### AK — On-satellite wake word (the HA microWakeWord pattern)
HA's 2026 direction is decisive: wake-word detection belongs on the satellite
when the device can carry it, and openWakeWord runs fine on a Pi. Jarvis
satellites currently stream ALL audio continuously to the server, which runs
the one process-global wake model — the documented "one mic source at a time"
constraint falls straight out of that.
- `satellite/satellite.py` gains local openwakeword (same `hey_jarvis` model
  the server uses; add to satellite/requirements.txt + a model-download note):
  buffer locally, detect locally, and only stream from detection until
  end-of-command + reply playback.
- Protocol: `hello` gains `"wakeword": "local"` — the server skips its wake
  phase for that connection and treats inbound frames as command capture
  directly (the followup-mode capture path already does exactly this). Browser
  and wakeword-less satellites keep the server-side path unchanged.
- Wins: no continuous audio off-device (privacy + Wi-Fi), server CPU freed,
  and **the single-mic constraint dies** — multiple satellites become
  legitimate because the server no longer runs shared wake-word state per
  stream. Barge-in during playback keeps working (satellite detects wake
  locally and sends `stop_playback` context — mirror K's semantics).
**Verify:** Pi satellite triggers only on "hey jarvis", no frames leave the
device while idle (tcpdump or a frame counter), two satellites coexist.

### AL — Webhook ingress (external events trigger agent turns)
OpenClaw's gateway takes webhooks; 12-factor agents (factor 6) says external
triggers should launch/resume agents through a simple API. Jarvis can only be
triggered by time (reminders/briefings/schedules/heartbeat), voice, chat, or
its own monitors — nothing external can poke it (an HA automation, a GitHub
webhook, an IFTTT/Tasker call from the phone).
- `POST /hooks/{name}` with per-hook bearer tokens (a `webhooks` table:
  name, token hash, prompt template, enabled — Settings-managed like
  schedules; NOT the JWT, so a leaked hook token can only fire its one hook).
- Firing renders the hook's prompt template with the (size-capped) request
  body and runs it through **the heartbeat-style mini tool loop** (ungated
  tools, taint refuse-mode, zero history rows) with the payload treated as
  untrusted content; result delivered as a due-now reminder + `events.notify()`
  — the exact AG delivery path, no new plumbing.
- Remote posture: hooks arrive via the tunnel by definition — the mini loop's
  floor (no gated tools ever) plus per-hook tokens is the containment.
**Verify:** an HA automation POSTs on door-open → Jarvis announces it (AJ);
wrong token 401s + audits; a prompt-injection payload can't reach gated tools.

### AM — Streaming STT + early endpointing (measure-first, pairs with P)
The 2026 local-voice literature converged on transcribe-while-capturing:
rolling faster-whisper over the growing buffer so the transcript is ready
~when the user stops talking, instead of Jarvis's capture-fully-then-
transcribe. On GPU this makes STT latency effectively vanish; on today's CPU
the overlapped windows may fight the LLM for cores.
- Implement in the server-side machine only (device.py — covers browser and
  satellites for free, the X-milestone lesson); local_voice.py mirrors later.
- Measure first: if rolling transcription on CPU costs more wall-clock than it
  saves, park it until P and fold the decision into P's re-baseline (where
  Voxtral-Realtime-class streaming models are also on the addendum).
**Verify:** perceived wake→first-spoken-token latency drops measurably; no
transcript quality regression on the standard test phrases.

**Measured — PARKED (2026-07-19).** `evals/stt_benchmark.py` (committed; Kokoro
synthesizes a 7.4s utterance, faster-whisper base/int8 transcribes it whole vs
rolling 1s windows, on the Mac Mini's i7-8700B): full-buffer transcribe 1.76s;
every intermediate window 1.4–2.9s — all over the 1s real-time budget, so
windows pile up; final window 1.73s, i.e. **0.03s saved** for **8.2x total
transcription CPU**. (Run alongside a live-model eval, so absolute numbers are
slightly inflated — the margin isn't.) Per this milestone's own gate: parked
until Milestone P, where the GPU re-baseline re-runs this script.

**Measured (2026-07-20), parked — do not implement on CPU.**
`backend/evals/run_stt_streaming_eval.py` benchmarks the naive rolling
approach faster-whisper actually supports (no incremental decoder — "rolling"
means repeated full re-transcription of a growing prefix, the worst case the
spec above already flagged as the risk): three synthesized command-length
utterances (3.1–4.4s) re-transcribed every 1s of growing buffer vs. today's
single call on the full utterance, on this machine's `base`/cpu/int8 model.
Result: **3.77x the total CPU time** for identical transcripts (no accuracy
difference at any window length) — confirms the milestone's own hypothesis
("overlapped windows may fight the LLM for cores") rather than the optimistic
case. Per AM's own measure-first clause: parked until Milestone P's GPU
re-baseline, where the addendum's Voxtral-Realtime-class streaming models are
already the planned alternative to hand-rolled rolling faster-whisper. No
`device.py`/`local_voice.py` changes made.

**Validated by this review (no action):** single continuous session across
origins (OpenClaw scopes sessions per chat — Jarvis's one-history design is
deliberate: one Jarvis, everywhere); facts-in-prompt ≈ Letta memory blocks;
AF sleep-time memory ≈ Letta's housekeeping heartbeat; explicit-history-per-
turn ≈ 12-factor's stateless reducer; device tokens + pairing ≈ OpenClaw
nodes. **Deliberately not adopted, again:** multi-agent fan-out/graders
(Agent SDK Dynamic Workflows), canvas/A2UI agent-editable UI surfaces, plugin
marketplaces, per-channel session routing — no single-user payoff. **Noted
for when forced:** the Agent SDK's PreToolUse-hook shape (one ordered gate
pipeline instead of approval/remote/taint checks at each choke point) is the
right refactor **the next time a milestone adds a fourth gate** — not before,
per the no-preemptive-rewrites rule.

## Queued milestones AN–AR (added 2026-07-11, from a fourth external-comparison review)

A fourth review, this time against the 2026 **agent-infrastructure** literature
rather than peer assistants or harnesses: the sandboxing consensus (Firecracker/
gVisor/WASM as the baseline for model-generated code), durable execution
(Temporal's agentic pivot, LangGraph checkpointing, MS Durable Task), the
observability/evals stack (Langfuse-class tracing, eval datasets gating model
swaps), and CaMeL-class deterministic injection defenses. **Validated, no
action:** the taint gate (AI) + gated egress + refuse-mode mini-loops is a
legitimate lightweight point on the CaMeL/FIDES spectrum (a dual-LLM quarantine
buys nothing at single-user cost); context engineering already implements the
write/select/compress/isolate playbook (facts+summary / G's gating / _KEEP_RAW
/ run_task's clean sub-context, plus AE's cache-stable prompt); audit log +
approval workflows already match the enterprise governance guides. Five genuine
deltas queued below. Proposed, not committed — the user green-lights each.
Recommended order: **AN then AO now (both CPU-friendly; AO must land before P
so the GPU re-baseline is measured, not eyeballed); AP next (needs a runner
decision); AQ and AR are low-priority while dev machine == prod machine.**
Deliberately NOT adopted: Temporal/LangGraph-style replay engines, hosted
observability platforms (Langfuse needs ClickHouse/Docker services), full
microVM isolation — all banned-dependency-class for one user.

### AN — Durable background tasks (restart-visible run_task)
`launch_task` (agent.py) is fire-and-forget asyncio. `_run_autonomous_task`
catches in-task exceptions and timeouts into `task_results` rows, but a
**backend restart mid-task loses the run silently**: no row is ever written,
nothing at startup notices, and Milestone Z's schedule loop advances
`next_run_at` BEFORE launching (its crash-safety choice), so a scheduled run
that dies with the process simply never happened. The industry answer is
checkpoint/replay; the right-sized single-user answer is **crash visibility,
not replay**.
- New `running_tasks` table (`id, goal, origin (chat|schedule), started_at`):
  INSERT in `launch_task` before `create_task`, DELETE in
  `_run_autonomous_task` after the `task_results` row is written (crash
  between those two writes double-reports rather than losing — fail-loud).
- Startup sweep in the lifespan (before loops start): every leftover row →
  `create_task_result(goal, "interrupted by a backend restart before it could
  finish")` + DELETE + `events.notify()` — the interruption arrives through
  the normal task_result channel (HUD, devices, Telegram).
- **No auto-relaunch** (deliberate): a task that was running when the process
  died shouldn't silently run again — tools aren't idempotent (emails,
  file writes). The user relaunches from the interruption message if wanted.
- **No mid-task checkpointing** (deliberate): the loop is bounded rounds over
  non-idempotent tools; replaying partial trajectories is the Temporal-class
  machinery the What-NOT-to-do rules exclude. Document the line.
- Tests: launch inserts the row, completion clears it, a seeded orphan row is
  swept into a task_result on startup, schedule-launched orphans carry
  origin=schedule.
**Verify:** kill the backend mid-`run_task` → restart → an "interrupted"
task_result event arrives; a normally-completed task leaves no residue row.

### AO — LLM metrics + tool-selection eval harness (must precede P)
Two halves of the same gap: the system records WHO called tools (audit log)
but nothing about the model itself — no latency, no token counts, no
measurement of the tool-selection flakiness HANDOFF.md documents. P's
re-baseline is currently a manual eyeball session; every future model swap
(qwen3 vs gemma4, Ollama vs API) deserves a number instead.
- **One completion wrapper:** a new `backend/llm.py` with
  `acomplete(kwargs, context)` — the ~10 direct `litellm.acompletion` call
  sites (7 in agent.py, heartbeat, sleep_memory, setup_api) route through it.
  The wrapper: wall-clock the call, extract `response.usage`
  (prompt/completion tokens; Ollama's prompt_eval counts where litellm maps
  them), INSERT a `llm_metrics` row (`created_at, context, model, latency_ms,
  prompt_tokens, completion_tokens, retried`), return the response unchanged.
  Contexts: `chat|stream|task|heartbeat|sleep|monitor|setup`.
- **Retry folded in (the minor resilience gap):** the wrapper retries ONCE on
  transient failure (connection refused / 5xx-class litellm exceptions) with
  a short backoff before surfacing the error — a hiccuping Ollama stops
  costing whole turns. Never retry a stream mid-flight (the stream call site
  wraps for timing only; usage recorded if the final chunk carries it, else
  latency-only — measure what's cheap, don't over-engineer).
- **Surfacing:** `GET /metrics/llm` (recent rows + 24h aggregates: avg/p95
  latency per context, tokens/day) and a read-only Settings panel beside the
  Security log. The `llm_metrics` table rides Milestone I's backups free.
- **Eval harness (the P prerequisite):** `backend/evals/tool_selection.jsonl`
  — ~20 prompt → expected-tool cases seeded from the historically flaky
  classes (read_page-vs-web_search with a URL given, weather, HA control,
  timers, memory saves, no-tool small talk) — plus `backend/evals/run_evals.py`,
  a CLI (NOT pytest — it needs the live model and is slow by design): for each
  case, run one real round (real registry, real `_select_tools` gating,
  `tool_choice` auto), score chosen-tool-vs-expected, print a table, write a
  timestamped results JSON so P's before/after is a file diff. Dataset
  committed; results dir gitignored.
- Tests (model-free): wrapper records a metrics row from a faked response,
  retry fires once on a faked connection error then succeeds, eval scorer
  grades a canned transcript correctly.
**Verify:** after a few chats `/metrics/llm` shows real latency/token rows;
`python evals/run_evals.py` scores the live model and writes a results file;
kill Ollama mid-turn → one retry, then a clean error message, `retried=1` row.

### AP — Contained code execution (sandbox tier for run_code)
`run_code`/`run_shell` are raw `subprocess.run` on the host (tools/computer.py)
with only a 30s timeout. Approval-gating is access control, not containment —
the user approves code they don't fully read, and it runs with full user
privileges. The 2026 baseline for model-generated code is kernel-level
isolation; the right-sized Windows-single-user version is a **Docker runner
tier**, not a microVM fleet. (Windows Sandbox is Pro-only — this machine is
Windows 11 Home — so Docker Desktop/WSL2, already used by other projects in
this workspace, is the available isolation primitive.)
- New setting `CODE_SANDBOX` = `off | docker` (default `off` — behavior
  byte-identical until opted in), Settings-editable with an AC-style Test
  button (`docker run --rm hello-world`-class probe).
- With `docker`: `run_code("python", …)` executes as
  `docker run --rm --network none --memory 512m --cpus 1 -v <scratch>:/work
  python:3.12-slim python -c <code>` — no network, no host filesystem beyond
  a per-invocation scratch dir, hard resource caps, same 30s timeout. Docker
  missing/broken → clear degrade message naming the fix, never silent
  host fallback.
- `run_code("powershell", …)` and `run_shell` **stay host + approval** — a
  Linux container can't run them, and their whole purpose is acting on THIS
  machine. The sandbox tier is for "compute something for me" code, which is
  also the class most likely to be model-garbage. Document the split in the
  tool usage text so the model knows sandboxed python has no host access.
- **Approval stays on** for sandboxed runs initially (defense-in-depth, not a
  gate swap); relaxing approval for network-none sandboxed python is a later
  user decision once trust is earned.
- **Env hygiene regardless of mode** (zero-dep, do first): audit what the
  child process inherits and pass a minimal explicit env — today's child gets
  the backend's full environment.
- Considered and dropped: Windows job-object caps on the host path
  (speculative complexity for weak isolation), WSL2-direct execution (shares
  /mnt/c by default — worse than Docker's explicit mounts), WASM runtimes
  (can't run arbitrary pip-using python).
- Tests (no docker needed): command construction (network none, mount paths,
  caps), degrade message when the docker probe fails, powershell/run_shell
  untouched by the flag, minimal-env assertion on the host path.
**Verify:** sandbox on → python code can't reach the network or read
`~/Documents`; docker stopped → clean degrade message; sandbox off → full
suite green with zero behavior change.

### AQ — Update path for the installed app (post-AD follow-through)
AD's setup.exe installs but can never update itself — every peer with an
installer ships an update path, and an always-on tray app that silently ages
is how installs rot. Low priority while dev machine == prod machine; queue it
so the design is agreed before a second machine exists.
1. **Version surfacing first (cheap, do now-ish):** stamp a version + build
   date into the backend at build time (`desktop/build-installer.ps1` writes
   it; `/health` and Settings → About display it). Today `desktop/package.json`
   says 1.0.0 forever and nothing displays anything.
2. **Update check, not auto-update:** the tray app (or a backend daily tick)
   fetches a static version manifest (`latest.json` — hostable on
   m4tthew.org's Pages for free), compares, and notifies "Jarvis X.Y is
   available" with a download link — the NSIS oneClick installer already
   upgrades in place, and V-item-1's `JARVIS_HOME` decoupling means `.env` +
   DB survive reinstall untouched.
3. **Full electron-updater later, if ever:** needs a real publish feed
   (GitHub Releases on a private repo needs auth; generic HTTP provider needs
   hosting the full exe) — defer until Jarvis is shared beyond this machine,
   same posture as AD's signed-artifact question.
- Tests: version endpoint returns the stamped value; manifest comparison
  logic (newer/equal/malformed).
**Verify:** build with a bumped version → old install notifies within a day →
running the downloaded installer upgrades in place with settings/memory intact.

**Step 1 done (2026-07-12)** — version surfacing only (the cheap "do now-ish"
piece); the update *check* (steps 2–3) stays deferred while dev == prod.
`backend/version.py` reads a `build_info.json` that `desktop/build-installer.ps1`
writes from `desktop/package.json`'s version + the build date and PyInstaller
bundles via `--add-data` (extracted to `sys._MEIPASS` at runtime); a dev run has
no such file and reports `{"version": "dev", "build_date": null}`. Surfaced on
`/health` (additive, still unauthenticated) and in the Settings header (`v1.0.0 ·
2026-07-12`, or "dev build"). `build_info.json` is gitignored (generated).
`tests\test_version.py` (4 tests: dev default, bundled read, malformed fallback,
/health carries it).

**Step 2 done (2026-07-13)** — the update *check* (steps 3's full electron-updater
stays deferred). A second machine now exists (a tester's install), so the check
shipped. `backend/update_check.py`: `compare_versions()` (newer/equal/older/
malformed, zero-padded) + a daily `run()` loop (always created; no-op when
disabled or on a `"dev"` build) that fetches a public manifest and records an
"update available" notice surfaced on `/health` (additive `update` object) and in
the Settings header as a download link. Check-and-notify only — the NSIS oneClick
installer does the in-place upgrade, `JARVIS_HOME` keeps `.env`/DB safe. Config:
`UPDATE_CHECK_ENABLED` (on) + `UPDATE_MANIFEST_URL`
(`https://m4tthew.org/jarvis/latest.json`, hosted at `m4tthew.org/public/jarvis/
latest.json`). Chosen hosting: manifest on m4tthew.org Pages (public, secret-free),
installer as a GitHub Release on the private repo (collaborators download
in-browser) — see `docs/ops.md` "Shipping an update". `tests\test_update_check.py`
(11 compare cases + 6 check_once/health tests). Release ops (cut the v1.0.0
baseline release, deploy the manifest) are the outward steps done at ship time.

### AR — Secrets at rest (DPAPI via keyring, optional hardening)
`.env` holds every secret in plaintext (JWT secret, API keys, bot tokens).
Industry practice is the OS credential store — on Windows, DPAPI through the
`keyring` package (Windows Credential Manager). Honest cost/benefit: a local
attacker running as the user can read Credential Manager too, so the real win
is against **accidental** exfiltration (folder syncs, file sharing, backups
of the install dir) — worthwhile, not urgent.
- Secret-classed fields only (tokens/keys/JWT secret — the `_FIELDS` registry
  in setup_api.py already knows which are secret-shaped): reads try keyring
  first, `.env` fallback **forever** (a desynced credential store must never
  lock the user out); `envfile.write_env_values()` grows a keyring-aware path
  that stores the real value in DPAPI and a `keyring:` sentinel in `.env`.
- One-time migration on startup when the flag is on: move populated secret
  fields into keyring, rewrite `.env` with sentinels, log it.
- Packaging: `keyring`'s Windows backend must survive PyInstaller
  (`--collect-all keyring` class — same lesson as Kokoro/sounddevice); the
  satellite keeps its own token file (different machine, different store).
- Config: `SECRETS_IN_KEYRING` (off by default). Off = today's behavior
  exactly; the fallback read order makes toggling safe both directions.
- Tests: sentinel round-trip (write → read resolves via faked keyring),
  fallback to `.env` when keyring raises, migration idempotence.
**Verify:** enable → `.env` shows sentinels, chat still works after restart;
disable → values restored on next write; a copied-off `.env` contains no
usable secrets.

**Done (2026-07-12)** — built as specced. `backend/secrets_store.py` is the
keyring seam: `prepare_writes()` (write) moves secret-classed values into the
credential store and substitutes a `keyring:<ENV_KEY>` sentinel; `resolve()`
(read) turns a sentinel back into the real value. Both wired at the two natural
choke points — `envfile.write_env_values()` runs every write through
prepare_writes (so put_config AND the OAuth/telegram writers get it for free),
and a `config.Settings` `model_validator(mode="after")` resolves any sentinel
field at load, **unconditionally** so a sentinel still resolves after the flag
is off (no lockout). Secret registry is `_FieldMeta.secret` (setup_api registers
those env keys) plus a seeded `JARVIS_PASSWORD`/`JWT_SECRET`/`TOTP_SECRET` base.
`SECRETS_IN_KEYRING` (off = plaintext exactly as today); enabling runs a one-time
idempotent startup `migrate()`. **Never lock out:** a keyring failure on write
keeps plaintext (never a dangling sentinel), on read resolves to "". Real
`WinVaultKeyring` (Windows Credential Manager) round-trip verified on this
machine; `keyring>=25` added to requirements + `--collect-all keyring` to the
installer. `tests\test_secrets_store.py` (8 model-free tests over a fake keyring:
sentinel round-trip, off byte-identity, plaintext-on-failure, empty/already-
sentinel skip, the Settings resolver, migration idempotence).

## Queued milestone AS (added 2026-07-12, from a Claude Code feature-comparison review)

A comparison against Claude Code / the Claude Agent SDK (the harness Jarvis is
built alongside) confirmed the by-now-familiar result: nearly everything Claude
Code has, Jarvis already has, has queued, or has deliberately declined
(subagents, plugin marketplaces, per-channel sessions, checkpoint/rewind — same
single-user reasoning as every prior review). Two Claude-Code capabilities are
genuinely absent. One is **Skills** (procedural-memory markdown) — already
queued as AH but mis-gated behind AB's embeddings, which it does not need; being
pulled forward and built now (titles-in-prompt + read-on-demand works long
before a library is big enough to want semantic retrieval). The other is
**agent self-planning**, queued here.

### AS — Agent self-planning for multi-step tasks (the TodoWrite pattern)
`_autonomous_task_loop` (agent.py) is a bounded round-loop — offer tools, run
calls, repeat up to `_TASK_MAX_ROUNDS` — with **no explicit plan**. The model
holds the whole goal in its head every round and re-derives what's left from the
message history. Claude Code / the Agent SDK's single biggest reliability
multiplier on compound work is the opposite: the agent writes an explicit
checklist, marks items in-progress/done, and re-reads it each step. This aims
straight at Jarvis's #1 documented weakness — multi-step tool-choice flakiness
on a weak local model (HANDOFF.md's recurring "looped through rounds without
finishing" class): a written plan is external scaffolding a small model can lean
on instead of tracking state implicitly.
- **Scope: run_task only, not interactive chat.** Single-turn chat doesn't need
  it (the What-NOT-to-do simplicity rule); the sub-agent loop is where multi-step
  work actually lives and where a plan pays off.
- **Design (prefer the minimal option):** an `update_plan(steps)` tool the
  sub-agent calls — a task-scoped list of `{step, status}` held on the loop's
  state (never a DB row; a plan that doesn't survive restart is fine — same
  trade-off as `_PENDING`/timers). The loop injects the current plan into each
  round's context and surfaces it in the `task_result` (and the HUD, as a
  checklist beside the existing task badge). A heavier "draft a full plan in
  round 0, then execute" gate was considered and is the fallback, not the
  default — it burns a guaranteed extra round before any work starts.
- **Measure-first — this is why AS is queued, not built.** Each round is ~3.5
  min on CPU (221s measured); a plan tool adds round(s) and tokens. On GPU that's
  free; on today's CPU it may cost more wall-clock than the reliability buys.
  **Build and measure against AO's eval harness** — extend `evals/` with a
  handful of multi-step cases and score task-completion with vs. without the
  plan tool. Fold the decision into P's re-baseline session, exactly like AM.
- **Interplay with AH (skills):** a completed task's plan is the raw material for
  a self-authored skill — AH's "offer to save the recipe after a successful
  run_task" becomes "save this plan as a skill." Build AS aware of that seam;
  don't couple them.
- **Deliberately NOT:** no plan for single chat turns, no persistent/replayable
  plan store (that's the Temporal/LangGraph machinery AN already ruled out), no
  forcing a plan on trivial 1–2 step tasks (the model skips update_plan when the
  goal is atomic — usage text makes that explicit, mirroring run_task's "never
  for single actions" line).
- Tests (model-free): `update_plan` records steps on task state and they render
  into the task-loop context + result; the tool is absent from interactive
  chat's offered set; a plan never leaks into conversation history.
**Verify:** with the plan tool on, a compound run_task ("research X, summarize,
save a note") produces a task_result showing the checklist worked through; the
eval harness reports a task-completion delta (the number that decides whether it
ships on CPU or waits for P).

**Done (2026-07-12)** — built the minimal option. `agent._UPDATE_PLAN_TOOL`
(NOT a `TOOL_DEFS` entry — kept off interactive chat by construction; appended
to the task loop's offered tools only when `task_planning_enabled`, run by an
inline branch like the taint gate, so a plan never touches conversation
history). `_autonomous_task_loop` holds a task-scoped `plan` list; `_render_plan`
becomes both the tool result (plan in-context) and, via `_with_plan`, a suffix
on the task_result. **Measure-first, off by default** (`task_planning_enabled`,
Settings → Advanced, read per launch) so it's byte-identical to today until P's
re-baseline decides it. Eval: `evals/task_planning.jsonl` (6 compound goals +
required-tool sets) + `run_task_planning_evals.py` — runs the real loop off-vs-on
with `_run_tool` stubbed (sequencing, zero side effects), scores completion as
`expected_tools ⊆ called`, prints the delta. Deviation from the sketch: no live
HUD checklist widget — the plan rides the task_result text (HUD/Telegram/devices
render it free); the live widget is deferred polish on an off-by-default feature.
The AH seam ("save this plan as a skill") is left uncoupled as specced.
`tests\test_task_planning.py` (7 model-free tests). Full suite **324 passed**.

## Milestone AT (added 2026-07-12, from a startup-reliability review)

### AT — Resilient process supervision (health-not-liveness watchdog)

**Trigger (a real incident):** a packaged `jarvis-backend.exe` was found running
for **4 days** — 1 thread, ~0.9MB, holding no ports, answering nothing. It was a
PyInstaller onefile **bootloader stub** whose worker child had died: Electron
spawned the backend as a child but only killed it on `window-all-closed`, so when
Electron exited uncleanly the backend orphaned and wedged. Nothing noticed because
the only check anyone made was "is a process alive," not "is it serving." Meanwhile
the tunnel (`cloudflared`, its own service) was forwarding to a dead `:8000`.

**Root problems this fixes:**
- **Wedge blindness** — a process can be alive but not serving. The fix judges the
  backend by `GET /health`, not liveness.
- **Split ownership** — Electron owned the backend's life, so a UI exit could kill
  or orphan it. The fix gives ownership to a dedicated supervisor; Electron becomes
  pure UI and the backend survives the window closing (it must — Telegram/voice/
  briefings run headless). Only tray **Quit** stops everything.
- **Fragmented startup** — four uncoordinated autostart mechanisms (installed
  Electron, a *stray leftover dev-Electron* Run-key entry double-launching every
  login, cloudflared service, Ollama shortcut) and no health supervision.

**Design — deliberately OS-agnostic** (fits the device-agnostic north star): the
supervisor is `backend/supervisor.py`, pure stdlib + subprocess + an HTTP poll, so
the identical logic runs on this PC, a Mac, or the Pi. No Windows Service / Task
Scheduler / systemd logic in the codebase — those are per-OS and were rejected.
- `watch` (alias `--supervise`): launch backend, honor a **startup grace** (90s —
  whisper/kokoro/radicale/backfill boot slowly and must not read as a wedge), then
  health-check every 30s and **restart after 3 consecutive failures** (crash *or*
  wedge). **Crash-loop backoff** 5s→5min (resets after a ≥60s healthy run).
- **Tree-kill on restart/stop** — the backend spawns **Radicale as a grandchild**;
  a naive single-process kill would orphan it, re-creating the exact zombie one
  layer down. Windows `taskkill /T`; POSIX `killpg` (backend spawned in its own
  session). Electron's quit path (`stopBackend`) tree-kills too, since Electron's
  own `kill()` would hard-terminate only the supervisor.
- **Single-owner guard** (no second supervisor; refuse to spawn atop a foreign
  backend on the port) + **rotating log** at `~/.jarvis/supervisor.log` — the
  "why did it restart at 3am?" trail that was previously nonexistent.
- `status`/`stop`/`restart` for a one-glance view and control. It **observes but
  does not manage** cloudflared/Ollama (they self-heal via their own OS mechanisms;
  managing them would drag OS-specific service commands back in) — `status` just
  curls their ports.

**Two supervision layers:** inner (portable) supervisor catches worker crashes/
wedges; the thin per-OS **outer** hook (Electron `openAtLogin`, or systemd
`Restart=always` on the Pi) restarts the supervisor itself if it dies. `/health`
covers the failure actually seen; the outer layer is the backstop.

**Packaged entry (option A — fewest moving parts):** `run_packaged.py --supervise`
routes to the supervisor, which relaunches the same exe (no args) as the worker —
one artifact, default behavior unchanged, heavy app imported only on the worker
branch so the supervisor stays lightweight.

**Deliberately NOT:** no Windows Service/scheduled task (per-OS, rejected); no
managing cloudflared/Ollama lifecycles; no deep readiness probe yet (`/health` is
shallow — catches whole-process wedge/crash, not a single stuck background loop or
an unreachable LLM; deeper checks noted as future).

**Docs:** `docs/ops.md` — the single "how Jarvis starts and stays up" reference
(boot chain, supervisor behavior, per-OS autostart one-liner).

**Done (2026-07-12)** — `backend/supervisor.py` + `run_packaged.py` routing +
`desktop/main.js` repointed to `--supervise` with a tree-killing `stopBackend`.
`tests/test_supervisor.py` (10 model-free tests: state machine, startup grace,
backoff paths, tree-kill helpers, dispatch/status). `docs/ops.md` written.
**Deferred (needs user OK — mutates the machine):** remove the stray dev-Electron
Run-key entry; confirm the single Jarvis login item.

## Queued milestone AU (added 2026-07-14, user request)

### AU — Message management: type-ahead queue, turn serialization, stop (the Claude Code pattern)

Claude Code lets you keep typing while the agent works: messages queue visibly,
deliver in order when the turn ends, and Esc interrupts a reply. Jarvis has none
of that — and on this CPU, where one turn can take minutes, "you can't say
anything until the reply finishes" is the single most-felt UX gap. Current
behavior, per origin:
- **HUD:** the input is `disabled={loading}` for the whole turn — typing is
  simply impossible, and the thought you had mid-turn is gone by unlock.
- **Backend:** nothing serializes interactive turns. Two `/chat/stream` calls
  (two tabs, or web + Telegram simultaneously) run two agent loops concurrently
  over the same history — an unguarded interleave the disabled input merely
  hides. `stream_chat` saves the user message up front and the reply only at
  `done`, so a mid-turn disconnect also silently loses the reply half.
- **/device:** typed `text` while busy is refused with a hard error ("busy — a
  chat is already in progress").
- **Telegram:** accidentally correct within itself (the poll loop awaits each
  message before fetching the next — natural FIFO) but races the other origins.

Build (three pieces, smallest set that closes it):
1. **Interactive turn lock** (the correctness fix): one module-level
   `asyncio.Lock` held for the body of `stream_chat` (acquired `async with`
   around the round loop, so cancellation/finalization releases it). All
   interactive origins serialize for free — `chat()` is already a consumer
   (Milestone O), covering `/chat`, `/chat/image`, device typed-text, and
   Telegram. An approval event ends the generator, so **the lock never waits on
   a human**; `resolve_approval`'s continuation re-acquires. Autonomous loops
   (run_task, heartbeat, hooks, sleep passes, monitors) have their own contexts
   and deliberately stay OUTSIDE the lock — they never touch conversation
   history mid-turn anyway.
2. **HUD type-ahead queue** (client-side, `page.tsx`): the input never disables
   while a reply streams; Enter while `loading` appends to a visible pending
   list (small chips above the input), and each `done` auto-sends the next.
   **Editing is tap-to-reclaim:** tapping a chip removes it from the queue and
   puts its text back in the input — the input IS the editor; edit and Enter
   re-queues. (If the input already holds text, the tap is ignored — never
   clobber.) Per-tab, in-memory — surviving a refresh isn't worth the plumbing
   (the `_PENDING`/timers durability trade-off again). No vitest extraction
   unless the wiring turns out messy; a FIFO of strings isn't speakQueue.
3. **Stop button** (the Esc analog): while a turn streams, a stop control
   aborts the fetch (`AbortController`); sse-starlette cancels the generator
   server-side. Catch the `CancelledError`/`GeneratorExit` in the stream path to
   save the partial reply to history with the `[interrupted]` marker (Milestone
   K's voice barge-in precedent) so memory matches what was seen, and release
   the turn lock via the `async with`. This also fixes today's silent
   tab-close case for free.

**Deliberately NOT:**
- **Mid-turn steering** (Claude Code injects queued messages between tool
  rounds of the running turn): real complexity, and feeding surprise context
  into a weak local model mid-loop is a reliability risk, not a feature.
  Queue-to-next-turn is the right single-user answer; revisit post-P if the GPU
  model makes steering trustworthy.
- **No server-side queue store or queue APIs** — the queue is per-tab UI state.
- **No in-place chip editing** — no per-chip text fields/edit state; tapping a
  chip reclaims its text into the input (see piece 2), which covers editing
  without new UI machinery.
- **/device typed-text keeps its per-connection busy error** — the global lock
  fixes the cross-origin race (a device chat now waits its turn instead of
  interleaving); per-device queueing of voice/text is speculative.

Tests (model-free, fake LLM): two concurrent `stream_chat` consumers serialize
(second's history writes land after the first's terminal event); a pending
approval does NOT hold the lock (a new turn runs while one waits); cancelling a
mid-stream consumer saves the partial reply with `[interrupted]` and releases
the lock for the next turn.

**Verify:** send a message, immediately type two more → they queue visibly and
send in order as each reply lands; text Jarvis on Telegram while a web turn
streams → answered after it, history cleanly ordered; stop mid-reply → tokens
stop, the partial reply stays on screen and in history marked interrupted.

**Done (2026-07-14)** — built as specced, two deviations found during build:
- **The interrupted-save is per-consumer, not in `stream_chat`.** What should
  land in history is what was *perceived*: the HUD saw yielded tokens (so
  `main._hud_chat_stream` — the `/chat/stream` body, extracted to module level
  for testability — tracks them and saves the partial on cancellation), while
  a voice device only heard spoken sentences (Milestone K's save in
  `device.py._barge_in` keeps that job, deliberately not unified). Putting the
  save inside `stream_chat` would have double-saved the barge-in case with the
  wrong content.
- **A held-lock deadlock in the device speaker-only deny path.** `stream_chat`
  holds the lock while suspended at a yield, so consumers must `aclose()` it
  when stopping early (all three now do, in `finally` blocks) — and
  `device._run_chat_streaming`'s auto-deny had to move to AFTER the stream is
  closed, because `resolve_approval` re-acquires the lock.
`tests/test_turn_lock.py` (4 model-free tests: serialization, approval never
holds the lock, cancelled stream saves `[interrupted]` + releases, settled
close adds nothing); `conftest` resets the lock per test. Full suite **381
passed**. **Live-verified** against the real dev backend + Ollama: a real
client disconnect three tokens into a streamed reply left
`"One, two, three, four, [interrupted]"` in history — which caught a bug the
unit tests couldn't: uvicorn delivers the disconnect through an anyio cancel
scope that re-cancels EVERY await in the frame, so the interrupted-save had to
run as its own shielded task (`asyncio.ensure_future` + `shield`) to survive.
Write-up: docs/agent.md "Turn serialization + interrupted streams".

### AV — Memory viewer/editor (see what Jarvis knows)

Everything Jarvis remembers lives in SQLite, invisible except through chat
("what do you know about me?") or the gitignored `backend/memory.md` dump.
Trust needs sight: seeing a wrong fact — and fixing or forgetting it on the
spot — is the point. A Settings **Memory** tab shows facts, the rolling
summary, notes, and contacts, with view + edit + delete. The Milestone Z
convention holds: creation stays chat/agent-driven; Settings is the
management surface.

Build (thin — every storage helper already exists in `memory.py`):
1. **`backend/memory_api.py`** (the `schedules_api.py` shape, auth on every
   route): `GET /memory` returns `{facts, summary, notes, contacts}` in one
   payload; `PUT`/`DELETE /memory/facts` (body `{key, value}` / `?key=` —
   keys, titles, and names are arbitrary user strings, so mutations ride the
   JSON body or query params, never path segments); `PUT /memory/summary` is
   a **content-only rewrite that preserves `last_summarized_id`** (the sleep
   memory `rewrite_summary` rule — editing text is orthogonal to what's been
   folded in); `GET /memory/note?title=` + `PUT`/`DELETE /memory/notes`
   (upsert body via `create_note`, which re-indexes); `GET
   /memory/contact?name=` + `PUT`/`DELETE /memory/contacts`. Semantic index
   stays in sync for free — `save_fact`/`forget_fact`/`create_note`/
   `delete_note` already handle it.
2. **Settings Memory tab** (`frontend/app/settings/page.tsx`): four
   holo-panels — Facts (per-row Edit-in-place/Forget), Summary (textarea +
   Save, helper text that Jarvis maintains it automatically), Notes (title
   rows expanding to a lazy-fetched body textarea + Save/Delete), Contacts
   (rows expanding to email/phone/relationship/notes + Save/Delete). Any
   mutation refetches the overview.

**Deliberately NOT:**
- **No add forms** — creating memories is what chatting with Jarvis is for;
  the panel manages what exists (the Milestone Z creation/management split).
- **No delete confirmations** — matches the webhooks/schedules panels; the
  daily backups (Milestone I) are the safety net.
- **No audit rows for Settings-side edits** — the audit log tracks *tool*
  calls; an authed human clicking in Settings isn't one (schedules_api
  precedent).
- **Contacts stay semantically un-indexed** (kind ∈ note|fact|document —
  unchanged).

Tests (`tests/test_memory_api.py`, model-free): every route 401s untokened;
overview round-trip over all four kinds; fact upsert + delete; summary
rewrite preserves the cursor; note body edit/read/delete with 404s; contact
update/delete with 404s.

**Verify:** seed a fact/note/contact/summary → Settings → Memory tab shows
all four → edit a fact value, reload, it stuck → forget it → gone.

**Done (2026-07-14)** — built as specced, no deviations.
`tests/test_memory_api.py` (15 model-free tests: per-route 401s, overview over
all four kinds, fact upsert/delete, summary rewrite preserves the cursor, note
and contact round-trips with 404s). Full suite **400 passed**. Live-verified
headless against an isolated instance: all four kinds render, a fact edit
persists across reload, Forget removes the row, a note body lazy-loads on
expand. Write-up: docs/memory.md "Memory viewer/editor".

## Queued milestone AW (added 2026-07-15, user request)

### AW — Slash commands in the HUD chat (built-ins + skills, the Claude Code pattern)

Typing `/` in the chat input should pop a command menu: a few built-in
deterministic actions plus every skill in the Milestone AH library, invocable
as `/<slug> <args>`. Two wins: discoverability (skills are invisible today
unless you ask), and determinism — a skill invoked by slash gets its markdown
injected into the turn directly, skipping the `read_skill` tool round (a real
cost at ~3.5 min/round on local CPU, and it sidesteps the HANDOFF.md
tool-call flakiness). Scope: HUD chat only — no Telegram command menu, no
voice grammar.

Build:
1. **`GET /skills`** (auth'd route in `main.py`): returns
   `[{name, description}]` via `skills._read_all()` — the popup needs a list
   and agent tools aren't reachable from the UI. Read-only; writes stay
   agent-driven through the approval-gated `write_skill`.
2. **`frontend/lib/slashCommands.ts`** (pure logic, vitest like
   `speakQueue`): the built-in registry, trigger detection (`/` at position 0
   only — mid-sentence slashes and URLs never trigger), prefix filtering, and
   completion. Built-ins, all client-side: `/help` (render the command list
   as a local system-style bubble, not saved to history), `/clear` (empty the
   on-screen transcript — a view reset, not a store wipe; reload re-hydrates
   from `/chat/history` and the help text says so), `/settings` (navigate).
   Built-ins win name collisions with skills.
3. **Popup in `page.tsx`**: input starting with `/` opens a filtered menu
   above the input (the AU queued-chips region); ↑/↓ move, Tab/Enter
   complete, Esc closes — and while the menu is open Esc must NOT fire the
   AU stream-interrupt (key-precedence over the existing binding). Skills
   fetched once from `GET /skills` on first trigger. An unmatched `/foo`
   sends as a normal message — a leading slash can be legitimate text, so no
   error state.
4. **Skill expansion in the backend chat path** (`agent.py`, before the LLM
   call): a message starting with `/<slug>` that matches a skill file has the
   skill markdown injected into the turn's context, with the rest of the
   message as the arguments; history saves the original `/<slug> args` text
   the user typed. The mechanism is origin-agnostic by construction (a
   Telegram user typing `/slug` gets it too) — only the UI affordance is
   HUD-scoped. No gating changes: the expanded turn is a normal agent turn
   and existing approval/remote blocks apply to whatever tools the skill
   leads to.

**Deliberately NOT:**
- **No server-side `/clear`** — the single main session (`DEFAULT_SESSION_ID`)
  is the model; deleting memory lives in Settings → Memory (Milestone AV).
- **No per-command argument schemas or forms** — skills take free text.
- **No Telegram bot-command registration** — HUD-only scope, revisit later.
- **No new tools and no gating changes.**

Tests: backend — `GET /skills` 401s untokened and lists seeded skills;
expansion unit tests (matching slug injects content and history keeps the
original text; unknown slug passes through untouched; args carried).
Frontend — vitest over `lib/slashCommands.ts` (position-0 trigger, filtering,
completion, built-in-over-skill precedence).

**Verify:** seed a skill → type `/` → popup lists built-ins + the skill →
`/help` renders locally → `/clear` empties the transcript → `/<skill> do X`
produces a reply that followed the skill's steps, with the original slash
text in history.

**Done (2026-07-15)** — built as specced, one addition beyond the spec: a
queued built-in (typed while a turn streams) runs locally when the AU drain
reaches it, instead of being sent to the model. Backend: `skills.expand_slash`
+ a one-line hook in `stream_chat` (after the history save, so `saved_text`
keeps the slash text) + `GET /skills` (`skills._read_all` made public as
`read_all`). Frontend: `lib/slashCommands.ts` (11 vitest tests) + popup/
dispatch in `page.tsx`. Full suite **406 passed** (+6 in
`tests/test_skills.py`). Live-verified against the dev backend + qwen3:8b: a
seeded `/slash-verify hello world` turn replied with the skill-prescribed
sentinel with `tools_used: []` — proof the body was injected without a
read_skill round — and history kept the slash text; the popup was driven
headless (Playwright, throwaway-cred instance on :8001): filter, Enter/Tab
completion, Esc dismissal (input preserved, no stream abort), local `/help`
bubble, `/clear`, and the mid-sentence-slash non-trigger all pass.
Write-ups: docs/tools.md "Slash invocation", docs/frontend.md
"Slash commands".

## Milestone AX (added 2026-07-15, user request) — DONE

### AX — Codex-style app shell (calm workspace redesign of the HUD) — DONE (2026-07-15)

Delivered in AX1 (`7a90a71`) and AX2 (`d09d869`). AX1 replaced the noisy
holographic HUD with the calm zinc workspace shell, responsive sidebar, welcome
state, rounded composer, and flat login treatment. AX2 completed the settings
and setup token/markup sweep and removed the temporary compatibility aliases.
Milestones AY–BB subsequently extended this shell with activity, scheduled
items, conversation history, and runtime context chips.

The Iron-Man holo HUD (Phases 12/25) is atmospheric but noisy: scanlines,
glitch jitter, chromatic aberration, glowing borders, and all-caps mono text
everywhere make long sessions tiring and make Jarvis read as a demo rather
than a daily tool. Rework the frontend into a calm, Codex-desktop-style app
shell (reference: `~/Projects/codex_example_UI.png` — left sidebar, centered
welcome with quick-action cards, rounded composer with context chips).
**Purely visual — zero behavior, API, or protocol changes.** The single main
session stays the model; the sidebar is navigation, not a conversation list.

Build (two phases, separately committed):

**AX1 — theme foundation + chat shell:**
1. **Tokens** (`globals.css`, `layout.tsx`): retire the scanline/grid body
   background, scan bar, glitch/chroma/sheen/projector effects. Neutral
   near-black palette (zinc scale), hairline borders, cyan demoted to a
   sparse accent (active nav, focus, the orb). Body font becomes Inter via
   `next/font` — Share Tech Mono stays only for timestamps/tool badges,
   Orbitron only for the sidebar wordmark. Keep `msg-in`, the voice-dot
   pulses, and the loader bar (recolored). `viewport.themeColor` follows the
   new background. **Compatibility layer:** `.holo-panel`/`.holo-brackets`/
   `.holo-panel-amber` are redefined as the new flat card styles (brackets
   become no-ops), so settings/setup/login inherit the calm look before AX2
   touches their markup.
2. **App shell** (`page.tsx` + new `components/Sidebar.tsx`): two-column
   layout. Sidebar (~240px; overlay drawer with a hamburger under `sm` —
   phones via the PWA matter): wordmark, nav (Chat, Settings, "What can
   Jarvis do?" opening the existing help modal), the Milestone Y timer pills
   and Milestone AU queued chips move here as sidebar sections, footer =
   connection dot + sign out. Main column: banners, transcript, composer.
3. **Welcome state** (empty transcript): the orb centered where Codex puts
   its logo, above a "What should we do, sir?" heading and four quick-start
   cards built from the existing SUGGESTIONS. Once messages exist the orb
   docks as a small always-animated instance at the top of the sidebar —
   Phase 25 is not deleted.
4. **Composer**: chips row (provider/model from `setupStatus.llm`, voice
   state) above a rounded input bar: + attach, input, mic, always-listen,
   circular send button that becomes stop while streaming. The slash menu
   becomes a floating rounded panel anchored above the composer. Approval
   card, update banner, no-brain banner, help modal restyled (amber stays
   for approval/warnings).
5. **Login** (`login/page.tsx`): same tokens — centered flat card, no glow.

**AX2 — settings + setup markup pass:** sweep the inline cyan/holo classes
in `settings/page.tsx` and `setup/page.tsx` onto the new tokens (mechanical
class swaps; structure and tab logic untouched), then delete the AX1
compatibility aliases.

**Deliberately NOT:**
- No multi-session / conversation-history sidebar — needs backend session
  management; its own milestone if ever wanted.
- No light mode, no theme toggle.
- No new npm packages — icons stay inline SVG, fonts via `next/font`.
- No behavior changes: every handler, socket, queue, approval, and slash
  flow untouched — if a diff line isn't className/markup/CSS/font wiring,
  it's out of scope.

Tests: none new — the vitest suites are pure logic and unaffected. Gate:
`tsc --noEmit` + `next build` (static export) clean; backend suite untouched.

**Verify (live, dev backend):** sidebar renders and collapses at mobile
width; welcome cards send; a streamed reply shows tool badges + stop; the
approval card, slash menu, timers, and queued chips all render in their new
homes; login/settings/setup match the theme; PWA theme color updated.

## Queued milestone AY (added 2026-07-15, user request)

### AY — Activity and Status Center — DONE (2026-07-15)

Delivered across three commits (roadmap, backend, frontend). Backend pytest
(422 passed), `tsc --noEmit`, vitest (23 passed), and the production build all
green; live-verified against the running server — timer→activity fan-out, unread
accounting, read-all, and idempotent dismissal (delete → 404 on re-delete) all
behave per spec, and the user signed off on the desktop UI checklist.

Add a persistent, global activity inbox for this single-user Jarvis instance so
current work, background tasks, completed reminders/briefings/timers, and
failures remain visible after a toast or socket event disappears.

**Backend:** add a capped `activity_items` SQLite table (newest 200) with full
body text, severity, unique source keys, read state, and permanent dismissal;
authenticated list/read-all/delete routes; task-result success/warning/error
status; idempotent activity creation for reminders, briefings, autonomous task
results (including timeout/failure/restart interruption), and completed timers.
Live events gain `activity_created`, durable `task_started`, and interactive
`tool_start`; the existing `tool` event remains the completion signal. Running
tasks are status-only — no cancellation API and no autonomous plan internals.

**Frontend:** add Activity to the sidebar with unread/running badges and a
focus-managed right drawer (full-width mobile sheet). It shows current chat
state, elapsed background tasks, expandable persistent results, read-all-on-open,
and per-item dismissal. Refresh on auth, relevant socket events, reconnect, and
open; show compact in-flight tool status while retaining historical tool badges.
Add accessible toasts for settings saves, clipboard actions, memory mutations,
recovery, and failures, while keeping inline errors. Desktop notifications become
an explicit drawer action rather than an automatic permission prompt. Preserve
the zinc AX theme, reduced-motion behavior, keyboard/focus accessibility, and
existing dependencies.

**Delivery:** roadmap, backend, and frontend are separate commits. Gate with the
backend pytest suite, frontend `tsc --noEmit`, vitest, production build, and a
desktop/mobile live checklist. Mark AY done only after that checklist passes.

## Queued milestones AZ / BA / BB (added 2026-07-15, user request)

Three Codex-app-shell (AX) parity additions, prompted by the Codex desktop
reference screenshot. Ordered by effort; build AZ first.

### AZ — Scheduled (upcoming) panel — DONE (2026-07-15)

Delivered across roadmap (`7c581d3`), backend (`9de0773`), and frontend
(`e1db6c4`) commits. Backend pytest (425 passed, 3 new), `tsc --noEmit`, vitest
(23), and the production build all green; live-verified against the running
server — `GET /scheduled` returns the three keys and `DELETE /reminders/{id}`
404s on a bad id. User signed off on the drawer.

The forward-looking sibling of AY's Activity center. Activity answers "what
happened"; Scheduled answers "what's coming." One aggregated, authenticated
`GET /scheduled` returns the three upcoming sources that already exist: unfired
reminders (one-shot AND conditional, `memory.list_reminders`, ordered by
`fire_at`), recurring scheduled tasks (`memory.list_schedules`, with
`next_run_at` + paused state), and active in-process timers (a new read-only
`tools.timers.active_timers()` over the `_timers` dict — no DB, ephemeral).

A right-drawer **Scheduled** entry in the sidebar (mirror AY's drawer shell:
focus trap, Escape, mobile full-width sheet, zinc theme) with a count badge of
upcoming items. Reminders get a Cancel action (new `DELETE /reminders/{id}` →
existing `memory.cancel_reminder`); recurring tasks reuse the existing
`/schedules/{id}` pause/resume (PUT) + delete (DELETE); timers render read-only
with a live 1 Hz countdown (they're seconds-to-minutes and already end
themselves — no new mutation surface). Refresh on drawer open and, while open,
on timer/reminder socket events. No new creation UI — creation stays chat-driven
(the approval-gated `schedule_task`/`create_reminder`/`set_timer` tools), the
Milestone Z/AV split.

### BA — Conversation history in the sidebar — DONE (2026-07-15)

Codex's "Projects" column = named, resumable threads; Jarvis is effectively
single-thread today (`GET /chat/history` hydrates only the current transcript).
Give history a session dimension: a `conversations` row (or a session id on
existing history rows) with an auto-generated title (reuse the rolling-summary
machinery — no new model dependency), a "Recent" list in the sidebar, and
click-to-resume. Largest of the three — it touches the memory data model, so it
gets its own focused milestone and a migration that backfills existing history
into one legacy conversation. Deliberately NOT: multi-user, per-thread settings,
or a separate vector index (AB already covers semantic recall).

Delivered smaller than feared — the message table already carried an (indexed)
`session_id` and the chat endpoints already accepted one; only the metadata was
missing. New `sessions` table (id, title, created_at, updated_at):
`save_message` touch-upserts the row on every write path (web, voice, Telegram,
device, interrupted streams), so rows materialize on first message — "New chat"
generates a client-side UUID and abandoning it never leaves an empty entry (no
POST endpoint at all). Migration seeds `main` — the permanent default thread —
as **General**; stray pre-BA debug session ids deliberately get no row (a
backfill-everything draft surfaced ~20 junk entries against the real DB and was
reverted). `_maybe_title` (agent.py, beside `_maybe_summarize`) names an
untitled session once after its first exchange via the same LLM path, falling
back to the truncated first user message; it runs before `_stream_rounds`'
"done" yield because every consumer acloses the generator on that event.
`GET /sessions` + `session_id` param on `/chat/history`; sidebar Recent list
with active highlight, New chat button, localStorage-persisted active thread
(defaults to main — pre-BA behavior unchanged until used). Known quirk kept:
socket-pushed messages (voice, reminders) append to whatever transcript is on
screen while persisting under main. Suite-wide `no_auto_title` conftest no-op
(same pattern as no_local_voice) keeps queued-fake-response tests honest;
test_sessions.py opts back in via a `real_title` marker. Backend pytest (438,
13 new), tsc, vitest (23), production build all green; live-verified on a temp
port against the real DB — fresh session auto-titled "Pong Response" by the
local model, resume returns its transcript, /sessions requires auth.

### BB — Composer context chips

Codex's composer carries origin/branch/model chips + an "Ask for approval"
affordance. Surface Jarvis's existing-but-invisible equivalents above the input:
the active model/provider (`LLM_PROVIDER` + resolved model name), the connection
origin (local vs. tunnel vs. Telegram), and the approval-gating state. Read-only
status chips first (small, no new backend beyond exposing current model/origin);
a click-through to switch model or toggle approval mode is optional polish, not
required for the milestone.

Delivered across backend (`78831a5`) and frontend (`e0c88b8`) commits.
Authenticated `/setup/status` now adds the text model resolved by
`agent._resolve_model`, the HTTP connection origin from `came_via_tunnel`, the
effective remote-restriction state, and whether the registry-derived approval
gate is populated. The composer replaces its old provider/default placeholder
with passive Model, Origin, and Approvals chips; the existing voice chip stays
beside them. Browser composers report Local or Tunnel; Telegram turns retain
their existing `origin="telegram"` audit label but have no browser composer to
render. There are deliberately no buttons, links, model switching, or approval
toggles. Backend pytest (439), `tsc --noEmit`, vitest (23), and the production
build all green. Live-verified on a temporary localhost server: the real
configured `ollama_chat/qwen3:8b`, local/tunnel origin split, enabled approval
gate, HTTP 200 shell, and all three labels in the served production assets.

**Delivery (all three):** roadmap, backend, frontend as separate commits per
milestone; gate each with backend pytest, `tsc --noEmit`, vitest, production
build, and a live check. AZ has no data-model change; BA carries a migration.

## Queued milestones BC / BD / BE / BF / BG (added 2026-07-16, UX audit)

The AX shell is visually settled; the next UX work targets daily interaction,
accessibility, and information architecture rather than another reskin.
Recommended order: **BC → BD → BE → BF → BG**.

### BC — Chat readability and composer ergonomics — DONE (2026-07-16)

Delivered in frontend commit `2916420`. Assistant replies now render safe
CommonMark/GFM through `react-markdown` + `remark-gfm` (raw HTML disabled),
with styled headings/lists/tables/inline code, fenced-code language labels and
copy controls, plus whole-reply copy. The composer is a bounded auto-growing
textarea with Enter-send, Shift+Enter newline and IME safety; the slash popup
still owns its keyboard controls. Image picker, paste and drag/drop converge on
the existing single-image path. Context chips scroll horizontally on phones,
and the shell/composer use `100dvh` plus safe-area insets.

Backend pytest (439), `tsc --noEmit`, vitest (28, 5 new), and production build
all green. An authenticated temporary-server check returned the app shell at
HTTP 200 and confirmed the rebuilt production assets contain the copy controls,
textarea/paste/drop handlers, Markdown styles, dynamic viewport, safe-area, and
context-strip rules. The interactive desktop/mobile visual smoke remains
pending because no browser surface was available in the verification session.

Make the main conversation materially easier to read and write:

- Render assistant Markdown with GFM tables/task lists, safe links, inline code,
  and fenced code blocks. Raw HTML stays disabled. Code blocks get a visible
  language label and copy action; every assistant message gets a copy action.
- Replace the one-line input with an auto-growing textarea (bounded height):
  Enter sends, Shift+Enter inserts a newline, while the existing slash popup
  keeps ownership of Enter/Tab/Escape when open.
- Accept a single pasted or drag-dropped image through the existing
  `POST /chat/image` path, with the existing preview/remove treatment. Multiple
  images and non-image attachments stay out of scope.
- Keep context chips readable on narrow screens via a single-line horizontal
  strip, and use dynamic viewport/safe-area padding so phone keyboards and
  notches do not cover the composer.

Deliberately not included: edit/retry/branch semantics (BG), multiple images,
file attachments, syntax-highlighting packages, or backend/protocol changes.
Gate: backend pytest, `tsc --noEmit`, vitest, production build, and a live
desktop/mobile check covering Markdown, copy, multiline send, paste/drop, slash
commands, image preview, chip overflow, and phone safe areas.

### BD — Unified shell and accessibility — DONE (2026-07-16)

Delivered in frontend commit `930620d`. Settings renders inside the real app
shell (sidebar, drawers, help modal) via the new `useShellSurfaces` hook; a
shared `Overlay` primitive gives every modal surface named-dialog semantics,
initial focus, a Tab trap (pure `lib/overlay.ts`, vitest-covered), Escape,
focus return, and body scroll lock; nav highlighting is `usePathname`-driven;
skip-to-main links, a global `:focus-visible` outline, and 44px touch targets
round it out. Backend pytest (439), `tsc --noEmit`, vitest (35, 7 new), lint
on touched files (only pre-existing findings remain), and the production
build all green. A 52-point headless Playwright pass on a temporary
localhost server verified desktop and mobile-viewport behavior end to end
(route transitions, drawer/dialog contracts, keyboard-only flows, touch
sizes, BC composer markers); an interactive visual smoke on a real
phone/desktop browser remains for the user.

Carry the app shell into Settings instead of swapping to a standalone page;
preserve the active route and the sidebar's status surfaces. Extract one shared
dialog/drawer primitive and move the mobile sidebar and capability-help modal
onto the Activity/Scheduled accessibility standard: role/name, focus trap,
Escape, return focus, body scroll lock, and 44px touch targets. Add skip-to-main
and visible keyboard focus treatment. No settings behavior or backend changes.
Verify keyboard-only navigation and desktop/mobile route transitions.

**Design (2026-07-16):** frontend-only, five pieces.

1. `lib/overlay.ts` — pure `trapTabTarget` + `FOCUSABLE_SELECTOR` (the Tab-wrap
   logic currently duplicated in both drawers), vitest-tested.
2. `components/Overlay.tsx` — the shared primitive: backdrop, named
   `role="dialog"` panel, initial focus, trap, Escape (stopPropagation so the
   chat page's global Esc stream-interrupt never fires underneath — slash-menu
   precedence rule), focus return, body scroll lock. Visuals via class props.
   ActivityCenter, ScheduledCenter, the mobile sidebar drawer, and the help
   modal all render through it.
3. `components/HelpModal.tsx` — help panel extracted from `page.tsx` onto
   Overlay; chat passes `onTry` (tap-to-try), Settings omits it and the
   examples render as text.
4. `components/useShellSurfaces.ts` — sessions/activity/scheduled state and
   handlers moved verbatim out of `page.tsx` so Settings renders the same
   sidebar and drawers; the chat socket keeps feeding the returned setters.
   Settings wraps its existing content in the `app-viewport` shell (main
   column becomes the scroll container; Recent-click/New-chat write the
   `session` localStorage key and navigate to `/`; the unsaved-changes bar
   offsets by the sidebar width on ≥sm). Sidebar active styling comes from
   `usePathname` (today Chat is hardcoded active), and the 1 Hz timer tick
   moves into Sidebar.
5. Skip-to-main links (`id="main"`), a global `:focus-visible` outline, and
   44px touch minimums on the sidebar/help-modal/drawer controls (Recent and
   queued rows 44px on mobile only, keeping desktop density).

### BE — Conversation management — DONE (2026-07-16)

Delivered in commits `de4a72e` (backend), `2def7cc` (frontend), and `5e10d00`
(dialog stacking fix). Backend pytest 454 (15 new), vitest 41 (6 new),
`tsc --noEmit`, lint on touched files (only the pre-existing timers finding),
and the production build all green. A 25-point headless Playwright pass on a
temporary localhost server verified grouping, search, rename (commit +
Escape cancel), delete confirm, undo (both paths, server-side verified),
main's missing delete control, active-session deletion, and the mobile
drawer flow — it also caught the dialog-stacking bug before ship. An
interactive visual smoke on a real phone/desktop browser remains for the
user.

Turn Recent into a manageable library: rename, delete with confirmation/undo,
search, and Today/Previous 7 days/Older grouping. Add authenticated session
rename/delete endpoints over the existing sessions table; deleting a session
deletes its history transactionally, while `main` remains permanent and can be
renamed but not deleted. Search is server-backed rather than limited to the
latest 20 rows. No folders, sharing, multi-user ownership, or semantic index.

**Design (2026-07-16):** thin backend additions, sidebar-local UI.

1. Backend — `memory.delete_session(id)` removes the session's conversations,
   summary row, and sessions row in one commit (aiosqlite's implicit
   transaction); `memory.search_sessions(q, limit=50)` LIKE-matches (escaped,
   case-insensitive) over session titles **and** message content across the
   whole table, newest first. Routes: `PATCH /sessions/{id}` renames (title
   stripped, non-empty, capped at 100 chars; 404 unknown; `main` renameable),
   `DELETE /sessions/{id}` deletes (400 for `main` — permanent; 404 unknown),
   and `GET /sessions` gains an optional `q=` that switches to search. Tests
   extend `test_sessions.py`, including "search finds a session outside the
   Recent top-20".
2. `lib/sessions.ts` — pure `groupSessions(sessions, now)` → Today / Previous
   7 days / Older buckets by local calendar day (SQLite UTC timestamps parsed
   with the existing `replace(" ","T")+"Z"` idiom), empty groups dropped;
   vitest-tested.
3. ToastProvider — optional action button (`toast(msg, kind, action?)`);
   toasts with an action stay 6s instead of 4s. Used for delete undo.
4. `useShellSurfaces(token, onSessionDeleted?)` — `handleRenameSession`
   (optimistic list update + PATCH, error toast reverts via refresh) and
   `handleDeleteSession` (optimistic removal + "Conversation deleted" undo
   toast; the DELETE fires only after the 6s window, undo restores via
   refresh; `onSessionDeleted` fires immediately so the chat page can leave a
   just-deleted active thread — chat starts a new session, Settings clears the
   `session` localStorage key). `searchSessions(q)` passthrough with token.
5. Sidebar — search input above Recent (300ms debounce; non-empty query shows
   flat server results, clearing restores the grouped list); grouped section
   headers from `groupSessions`; per-row rename (pencil → inline input,
   Enter/Escape) and delete (trash → small Overlay confirm dialog) controls,
   hover/focus-revealed on desktop and always visible on mobile; no delete
   control on `main`. Both pages (chat, Settings) wire the new props.

Deliberately not included: folders/pinning, bulk actions, semantic search,
soft-delete on the server. Gate: backend pytest, `tsc --noEmit`, vitest,
production build, plus a live check of rename/delete/undo/search/grouping.

### BF — Settings and onboarding simplification — DONE (2026-07-16)

Delivered in frontend commit `acc375c` (`frontend/app/settings/page.tsx`,
`frontend/app/setup/page.tsx`). Settings gained URL-backed category tabs
(`?tab=`, with history sync), a settings search box that jumps to matching
sections, a persistent unsaved-changes bar with dirty-navigation protection
(`beforeunload` plus an in-app link guard — the App Router consumes
cross-page `popstate` before page listeners run, so that guard was dropped
rather than shipped broken; back-button leaves stay unguarded by design), one
consolidated restart-required summary replacing the old per-field hints, and
an optional-setup checklist on the Integrations tab. The setup wizard was
reframed around two required outcomes (secure the account; choose and test a
brain) plus the same resumable optional checklist, with step deep links via
`?step=` guarded so they can never bypass the required outcomes, and the
brain step now requires a passing test call before advancing (the old skip
option was removed). Two fixes surfaced in the post-implementation smoke
pass: refreshing setup status before advancing past the account step (stale
`needs_onboarding` was bouncing the wizard back to step 0), and dropping the
popstate guard noted above. No integration behavior or config schema
changes. Gate: backend pytest, vitest, `tsc --noEmit` + production build, and
a 17-point headless Playwright smoke of both pages (tab URL/history sync,
search jump, dirty guards, restart banner, checklist, wizard deep-link
guard).

Make the 1,700-line settings surface easier to navigate: URL-backed tabs,
settings search, a persistent unsaved-change bar, navigation protection for
dirty edits, and one consistent restart-required summary. Reframe first-run as
two required outcomes (secure the account, choose/test a brain) followed by an
optional integration/component checklist; users can resume the checklist later
in Settings. No integration behavior or config schema changes.

### BG — Message-level controls — DONE (2026-07-16)

Delivered as backend + frontend commits. Storage got explicit lineage first, as
specced: `conversations.parent_id` (NULL = root) plus `sessions.active_leaf_id`,
with a startup migration backfilling every pre-BG transcript into one linear
chain (verified against a copy of the production DB — 192 rows, zero bad
chains/leaves). History ordering is the parent chain from the active leaf,
id-ascending; `save_message` chains onto the leaf and always advances it, so
existing write paths (voice, Telegram, device, interrupted saves) needed no
changes. New endpoints: `POST /chat/retry` (sibling regeneration via
`agent.stream_retry`), `POST /chat/edit` (fork via `stream_chat(parent_id=…)`),
`POST /chat/branch` (switch path, descending newest children), and
`/chat/history` now carries `id` + `siblings`. The summarizer and sleep-memory
deliberately stay on raw table order (documented in `docs/memory.md`). Frontend:
Retry under replies, inline Edit on user messages (hidden on image turns — the
image bytes aren't stored), ‹ n/m › branch controls, and interrupted replies
render a `⚠ interrupted` badge with the marker stripped; server ids/siblings are
annotated onto the streamed transcript non-destructively (`annotateFromServer`
in `lib/messages.ts`, unit-tested) so tool badges and error bubbles survive.
Gates: backend pytest 471, `tsc --noEmit`, vitest 54, production build, and a
17-point live smoke on a temp localhost server with the real
`ollama_chat/qwen3:8b` (chat → retry → branch back → edit, plus 404/400
validation and the migration checks above).

## Milestone BH (added 2026-07-17, user request) — DONE

### BH — Workspace panels: terminal, browser, diff, and overflow menu (the Claude Code chrome) — DONE (2026-07-17)

Give the app shell a top-right toolbar of workspace panels, modeled on the
Claude Code desktop chrome:

- **Terminal button** (`>_`) — opens a terminal drawer running through the
  existing `run_shell` path, so every command inherits the current gating:
  approval-gated on host mutation, and unavailable entirely from remote
  origins (`_REMOTE_BLOCKED` — the panel simply doesn't render over the
  tunnel or Telegram). Not a raw PTY to start: command in, output out,
  scrollback, working directory shown. A real interactive PTY (streaming,
  ctrl-c) is a stretch goal and needs its own security review.
- **Browser button** — surfaces what the browser-automation tools are doing:
  the current page URL/title plus the latest screenshot from the existing
  browser session, updating as browser tools fire. Read-only view first;
  interactive control is out of scope.
- **Diff button** — shows what Jarvis changed on disk this session. Requires
  capturing a before-snapshot in the `write_file` path (content is already
  in hand at approval time) and rendering old→new per file; list of touched
  files with expandable unified diffs.
- **Three-dot overflow menu** — collects the header's secondary actions
  (help/capabilities, activity, scheduled, settings shortcuts, sign out)
  so the toolbar stays icon-only and calm.

Panels are drawers using the existing `Overlay.tsx` primitive (focus trap,
Esc precedence, body scroll lock). Each button shows a subtle activity dot
when its panel has something new (a command ran, a page loaded, a file
changed). Frontend-first milestone; the only backend additions are the
write_file before-snapshot and a small endpoint/event per panel.

**Delivered:** `backend/workspace.py` (APIRouter `/workspace/*` + the
session-scoped edit ring buffer): `POST /shell` runs one user-typed command
through `tools.computer.run_shell` (same timeout/minimal env), audit-logged
as origin `terminal`, 403 when `came_via_tunnel`; `GET /browser` returns
url/title/base64 screenshot from the live playwright page via
`browser_state()` in `browser_automation.py` (never spawns a browser —
`{active: false}` when idle); `GET /diffs` renders difflib unified diffs
newest-first (`/dev/null` header marks created files, 20k-char payload cap).
Capture hooks into `agent._run_tool`'s write_file branch: snapshot before,
record only after a successful write — every path (chat, stream, approvals,
autonomous tasks) funnels through it. State is deliberately process-local
(`workspace.reset()` in lifespan, like `events.reset()`); the durable record
stays the audit log. Frontend: `WorkspacePanels.tsx` renders the four-button
toolbar top-right of `main` (terminal button omitted entirely under
`remote_restrictions`), drawers styled after ActivityCenter; the terminal
keeps focus on its command input (a TerminalDrawer effect runs after
Overlay's generic initial-focus, which otherwise lands on ✕ and makes Enter
close the drawer — found by live-driving it); the browser drawer polls every
4s while open; dots key off tool names in the existing stream/`tools_used`
events (`run_shell`/`browser_*`/`write_file`) and clear on open. Overflow
menu reuses Overlay with a transparent backdrop: Capabilities, Activity,
Scheduled, Settings, Sign out — all existing handlers. Gates: pytest 483
(11 new in `test_workspace.py`), tsc, vitest 54, static build, plus a live
smoke on localhost: terminal round-trip with cwd header, tunnel-header 403,
browser/diff empty states, overflow → Activity drawer. Known follow-ups:
populated-diff and live-browser visuals not yet exercised end-to-end in the
UI (the local qwen model narrated its tool call as text instead of emitting
one — HANDOFF.md's known flakiness; the capture path is pytest-covered), and
background-task tool calls don't light dots (no client-side event stream for
them yet).

## Milestone BI (added 2026-07-17, user request) — DONE

### BI — Real interactive terminal (PTY over WebSocket, the BH stretch goal) — DONE (2026-07-17)

Upgrade BH's one-shot command runner into a fully working terminal: a real
shell process on a PTY, streamed bidirectionally, so interactive programs,
line editing, colors, ctrl-c, tab completion, and a persistent working
directory all just work.

- **Backend:** `WS /workspace/terminal` (JWT on the handshake like `/device`;
  reject `came_via_tunnel` handshakes outright — the drawer already doesn't
  render remotely, this enforces it). Spawn the user's real shell on a
  pseudo-terminal: stdlib `pty` on POSIX, ConPTY via `pywinpty` on Windows
  (new dep — add its `--collect-all` to the PyInstaller command per
  docs/desktop.md). Frames: client→server `{input}` keystrokes and
  `{resize, cols, rows}`; server→client raw output chunks. One session per
  backend process, kept alive across drawer close/reopen (reattach shows
  recent scrollback from a ring buffer); explicit kill button + idle timeout.
- **Environment:** the full user environment, not `_minimal_env()` — this is
  the user typing in their own shell on their own machine, not the agent
  running a tool. That asymmetry is deliberate and must stay: `run_shell`
  (the agent's tool and any BH-style fallback) keeps the trimmed env.
- **Audit:** session-level, not per-command — log open/close (origin
  `terminal`) with duration. Raw keystroke logging is off the table
  (passwords get typed into terminals); note the deliberate trade vs BH's
  per-command audit rows in docs/security.md.
- **Frontend:** `xterm.js` + fit addon in the existing terminal drawer —
  first heavyweight UI dep, scope-confined to the drawer (same deliberate
  scope-break pattern as vitest in Milestone Q). Feed the socket, forward
  resize on drawer/viewport changes, keep Overlay's Esc-to-close from
  swallowing Esc typed into the terminal (xterm gets the keydown first;
  only an unfocused Esc closes the drawer).
- **Fallback:** if the PTY dep is unavailable (or the socket drops), the
  drawer degrades to BH's one-shot POST /workspace/shell mode rather than
  going dark.

Security review is part of the milestone, not an afterthought: this hands a
live shell to anyone holding a valid JWT on localhost — document why that's
equivalent to the existing surface (an approved run_shell already executes
arbitrary commands; localhost + JWT is the same trust boundary as the
desktop app itself), confirm the tunnel/Telegram block on the handshake with
a test, and add the kill-switch setting (`terminal_enabled`, default on,
restart-required) for users who want the surface gone entirely.

**Delivered:** `backend/terminal.py` owns one process-local terminal session
with a 100k-character scrollback ring, 30-minute input/attach idle timeout,
single-client reattachment, resize/input forwarding, explicit kill, and clean
shutdown. POSIX uses stdlib `pty` with the user's real `$SHELL`, cwd, and full
environment; Windows uses `pywinpty`/ConPTY (conditional dependency and
`--collect-all winpty` in the installer). `WS /workspace/terminal` authenticates
the query-param JWT, rejects tunnel handshakes before accept, and honors the
restart-required `TERMINAL_ENABLED` kill switch. Audit rows contain only session
open/close, duration, and close reason—never input. The xterm.js + fit-addon
panel dynamically loads the heavyweight terminal code, forwards data and
resize events, keeps focused Escape inside xterm, reconnects to persistent
scrollback, offers Kill session, and drops into BH's one-shot command UI on
component/socket/PTY failure with an explicit retry. A visual follow-up docks
the terminal as a vertically resizable workspace band between chat and the
composer (rather than covering either), adds full truecolor ANSI theming and
polished session chrome. Security and packaging
tradeoffs are documented in `docs/security.md` and `docs/desktop.md`. Gates:
workspace/setup pytest 41, full pytest 487 plus the sandbox-blocked sysctl test
passing separately (488 total), tsc/build, vitest 54, and a real macOS PTY smoke
covering stream → detach → replay → kill.

## Milestone BJ (added 2026-07-17, user request) — DONE

### BJ — Workspace dock: browser view joins the terminal as tabbed side panels — DONE (2026-07-17)

Fold the browser view into the terminal's docked side panel instead of an
Overlay drawer, VS Code style: one full-height dock on the right edge of the
chat column that pushes the chat over (never covers it), with a tab strip to
switch between Terminal and Browser. Motivation: the drawer blocked the chat
while open; the dock keeps both the conversation and the workspace panes
interactive simultaneously.

- **One dock, shared geometry** — a single drag-resizable width (persisted,
  `jarvis.dockWidth`, migrating the BI `jarvis.terminalWidth` value) serves
  both tabs; the resize handle, 320px floor, and 85vw mobile cap carry over.
- **Terminal survives tab switches** — the terminal pane stays mounted (CSS
  `hidden`) while the browser tab is showing, so switching never drops the
  PTY socket or its xterm buffer; refits skip while the pane is zero-width
  (fitting a `display:none` box would collapse the PTY to minimum cols), and
  focus returns to the shell when its tab does.
- **Per-pane status strips** — the dock header is tabs + close only; each
  pane carries its own slim strip (terminal: connection dot, mode, Clear /
  Kill; browser: activity dot, current URL, read-only label).
- **Toolbar becomes toggles** — the top-right terminal and browser buttons
  toggle their dock tab (active state mirrors the open tab, dots still clear
  on open); the diff drawer and overflow menu stay Overlay drawers. Remote
  origins get a browser-only dock — the terminal tab doesn't render, same
  `_REMOTE_BLOCKED` mirror as before. UX deltas from the drawer: the browser
  pane no longer closes on Esc (it's a persistent panel now, and Esc keeps
  meaning stream-interrupt in chat), and it polls only while its tab is
  actually visible.

**Delivered:** frontend-only — `WorkspaceDock` + `TerminalPane` +
`BrowserPane` replace `TerminalPanel` + the browser Overlay drawer in
`WorkspacePanels.tsx`; `page.tsx` swaps `terminalOpen` for a `dockTab`
(`"terminal" | "browser" | null`) with select/toggle handlers. No backend
changes. Gates: tsc + static build, vitest 54, pytest 489 (unchanged
backend), and a live localhost smoke: open terminal → run commands → switch
to browser tab (empty state + poll) → switch back → same shell process,
buffer, and focus; toolbar toggles and drag-resize verified in both tabs.

## Milestone BK (added 2026-07-19, user request) — DONE

### BK — Visual overhaul: depth, blue-black palette, accent conviction — DONE (2026-07-19)

The user's verdict on the AX-era look: "cheapy and weak." Root causes: flat
neutral-zinc surfaces with hairline borders, a colorless white primary button,
and the cyan brand accent used only as trim. Visual-only redesign — no layout,
route, or behavior changes:

- **One blue-black surface family** (`globals.css` tokens): app bg `#07090e`
  with fixed ambient radial glows (faint cyan bloom top-center, cool wash at
  the edges), sidebar/surface/raised in the same hue ramp, slate-tinted
  hairlines. Everything (chat, dock, login, settings via shared tokens) sits
  in one atmosphere instead of gray boxes on black.
- **Depth as a system**: `surface-card`/`surface-raised` get a 1px inner top
  highlight + layered shadow + subtle vertical sheen; inputs are inset-dark
  (`field-calm`); quiet thin scrollbars app-wide (the terminal's treatment,
  generalized).
- **Accent with conviction**: primary button and send button are lit cyan
  gradients with glow; user messages are `bubble-user` (cyan-tinted panel,
  asymmetric corner) replacing the flat white block; active nav/session rows
  get a glowing cyan rail; unread badge is cyan.
- **Typography**: hero heading in a white→slate gradient (`text-hero`),
  Orbitron+HUD-mono login lockup, HUD-mono uppercase context chips.

**Delivered:** `globals.css` (tokens + primitives), `page.tsx` (bubbles,
composer, chips, send, welcome), `Sidebar.tsx` (shell gradient, nav rail,
badges, cards), `login/page.tsx` (stage-light lockup). In-bubble edit
controls restyled for the dark bubble. Gates: tsc + static build, vitest 61,
pytest 490, live screenshots of chat/welcome/login at desktop width.

## Milestone BL (added 2026-07-19, user request) — DONE

### BL — VS Code-style workspace sectioning and layout customization — DONE (2026-07-19)

The screen becomes composable sections the user arranges, VS Code style —
[sidebar | editor + panel] over a full-width status bar:

- **Sidebar**: drag-resizable width (190–400px, `jarvis.sidebarWidth`) and
  collapsible to a 48px icon rail (`jarvis.sidebarCollapsed`) with all nav
  actions, an activity dot, and the connection dot; Ctrl/Cmd+B toggles it
  (guarded so inputs and the terminal — tmux prefix — never lose the chord).
  Implemented inside `Sidebar.tsx`, so Settings gets it for free; mobile
  keeps the drawer.
- **Movable workspace dock**: the terminal/browser dock docks right (width
  drag) or bottom (height drag, `jarvis.dockHeight`), toggled from a header
  button and persisted (`jarvis.dockPosition`). Both modes keep the same
  React tree position (the dock is always the second child of the workspace
  column, which just flips flex direction), so moving the panel never
  remounts the PTY — verified live: run a command, move the panel, same
  shell and scrollback both ways.
- **Status bar**: a 24px full-width strip (connection, voice state, model,
  origin, approvals — the old composer context chips, relocated), so the
  composer is just the input again.
- **`lib/layoutPrefs.ts`**: the persistence/clamping helpers, unit-tested
  (5 cases; parseFloat semantics so stored junk falls back instead of
  clamping to min).

**Delivered:** frontend-only. Gates: tsc + static build, vitest 66, pytest
490, live browser verification of collapse/expand, both dock positions with
a surviving PTY, and the status bar. Known cosmetic remainder: the top-bar
buttons stay top-right in bottom-dock mode (dock toggle reachable there).

## Milestone BM (added 2026-07-19, user request) — DONE

### BM — Independent draggable/resizable terminal and browser panels — DONE (2026-07-19)

BL's dock made terminal and browser tabs of one panel; the user wants them
separate: both open at once, each draggable and resizable. Now each is its
own panel with its own zone (right or bottom edge of the workspace area):

- **Layout engine** (`lib/panelLayout.ts`, 8 vitest cases): pure geometry —
  per-zone sizing (right zone full-height, bottom zone left of it, VS Code
  style), two panels in one zone split it (right: stacked vertically,
  bottom: side by side) with clamped split ratios, plus the drag-target hit
  test (generous edge bands).
- **No-remount invariant**: panels render as absolutely-positioned boxes at
  stable tree positions (`PANEL_ORDER` map keyed by id) inside
  `WorkspaceArea`, which wraps the chat column and pads it by the reserved
  zone space. Re-docking, opening the other panel, or resizing is a style
  change only — verified live: the same shell survived two drags and a
  split resize (`pwd` still executed).
- **Drag-to-dock**: grab a panel header (grip cursor; header buttons
  excluded), edge bands highlight as drop targets, drop re-docks. A header
  button toggles right/bottom as the accessible non-drag path.
- **Resize**: zone edges drag (width for right, height for bottom); shared
  zones get a split divider. Everything persists: per-panel zone
  (`jarvis.panelZone.*`, seeded from BL's dock position), zone sizes
  (`jarvis.dockWidth`/`dockHeight` carried forward), splits
  (`jarvis.rightSplit`/`bottomSplit`).
- `page.tsx`: `dockTab` becomes `openPanels` (independent toggles, dots
  unchanged); toolbar buttons reflect per-panel open state.

**Delivered:** frontend-only. Gates: tsc + static build, vitest 74, pytest
490, live verification of both-open stacking, both drags, both split
dividers, and shell survival throughout.

## Milestone BN (added 2026-07-19, user request) — DONE

### BN — The browser panel becomes a usable browser (shared with the agent) — DONE (2026-07-19)

The panel was a read-only screenshot of the agent's Playwright session; now
the user can drive it like a normal browser — same page, same session, so
human and agent hand the browser back and forth:

- **Backend** — `POST /workspace/browser/action` (`workspace.py`):
  navigate / click(x,y) / type / press / scroll / back / reload against the
  same `_page_instance` the `browser_*` tools use; every response returns
  `{result, state}` so the panel repaints immediately. Terminal doctrine
  applies: the user acting IS the approval, tunnel origins 403, navigations
  land in the audit log (`browser_user`), keystrokes deliberately don't
  (sensitive + flood). Special keys are allowlisted; navigate from the URL
  bar may start the session; schemeless URLs get https://.
- **Thread-affinity fix (pre-existing latent bug)** — Playwright's sync API
  is greenlet-bound to its starting thread, but `asyncio.to_thread` rotates
  pool threads; under the live server the second call died with "Cannot
  switch to a different thread". All browser calls (the agent tools too)
  now run on one dedicated single-thread executor.
- **Frontend** (`BrowserPane`) — URL bar (mirrors the live page unless
  focused), back/reload, busy/active dot; clicks on the screenshot scale
  display→page coordinates; typing and allowlisted keys forward while the
  view is focused; wheel deltas batch (120ms) into scroll actions; poll
  tightened to 3s with immediate repaint after each action.

**Delivered.** Gates: pytest 494 (4 new: dispatch, tunnel 403, unknown-kind
400, sync guards), vitest 74, tsc/build, and a live end-to-end drive:
URL-bar navigate to example.com (session started from the panel),
click-through on a link (→ iana.org), Back (→ example.com), with the real
Chromium window following along.

## Milestone BO (added 2026-08-09, user request) — DONE

### BO — Zero-LLM quick commands + custom voice phrases — DONE (2026-08-09)

The user wants "Alexa-style" instant actions — no model round-trip, no
tool-selection guesswork, works identically typed or spoken. `backend/quick_commands.py`
pattern-matches the raw message text and calls the underlying tool function
directly, hooked into `agent.stream_chat()` right after the user message is
saved but before any LLM call — the single choke point chat, `/chat/stream`,
satellite devices, and the native voice loop all already funnel through, so
one matcher covers typed and spoken input for free.

- **Built-in patterns**: timers (`/timer 5`, "set a timer for 5 minutes",
  "set a 20 minute timer for the oven", list/cancel) and lights/switches
  (`/lights off`, "turn off the lights", "turn on the kitchen lights", "turn
  the living room lights off"). Only tools already ungated and not
  remote-blocked in `tool_registry.py` are eligible — this bypasses the
  approval state machine and taint gate entirely, so scope is enforced by a
  registry-safety test (`test_quick_commands.py`), not a runtime check.
- **`tools/homeassistant.py` gained `find_and_control(name, action)`** —
  fuzzy name/entity_id substring match over light/switch entities, controlling
  every match. Kept separate from the model's own `list_devices` →
  `control_device(entity_id, ...)` path, which already has an exact id.
- **Custom phrases** (`memory.custom_phrases` table + `backend/phrases_api.py`):
  Settings-managed exact-trigger phrases ("daddy's home" → on, filtered to
  "govee") for things that will never be a generic pattern worth hardcoding.
  Matched first, before the built-in patterns. Created/deleted via
  `/phrases` (auth'd); the model never authors one — the whole point is a
  trigger that never reaches the LLM. Settings → Automation gained a "Custom
  phrases" panel (add/list/delete) next to Webhooks.
- A match saves the assistant reply to history and logs the audit entry the
  same as a normal tool call (`tools_used`/`tool_details` populated), so the
  HUD's per-message tool badge and the security log both show it happened.

**Delivered.** Gates: pytest 528 (32 new: quick_commands matching + registry-
safety invariant, custom-phrase CRUD + API round-trip), vitest 74, tsc/build.
Live HA verification (turning off a physical device) deferred until an HA
instance exists, same as Milestone H.

## What NOT to do

- Don't add a queue/broker, an ORM, or a plugin framework — existing patterns
  (TOOLS dict, asyncio tasks, aiosqlite) scale fine for one user.
- Don't rewrite `agent.py` into the Core boxes preemptively — extract pieces
  only when a milestone forces it (B will).
- Don't touch the personality prompt — the "traits, not movie quotes" decision
  (Phase 7) is deliberate and confirmed good.

## Loose ends carried over (still true from HANDOFF.md)

- ~~Electron installer rebuild~~ — done via Milestone AD's
  `desktop/build-installer.ps1` (2026-07-11): fresh exe + installer, full
  `--collect-all` set, torch/image-gen excluded by default (266MB exe / 342MB
  installer, down from 440/518).
- Spotify/Discord/GitHub need credentials in Settings for live use.
- Phase 11 (bare "Jarvis" wake word) — **in progress, see below**, no longer
  simply deferred.
- Local-CPU reality: one tool-schema-laden qwen3:8b round ≈ 3.5 min (measured
  221s). Everything above gets dramatically better on GPU or an API model.

## Phase 11 — Custom "Jarvis" wake word (2026-07-20, in progress)

openWakeWord only ships pretrained models for a fixed phrase list
(`hey_jarvis` among them) — no generic "any word" mode. A bare "Jarvis" wake
word needs actually training a new classifier. openWakeWord's own maintainer
recommends a **two-stage approach** for exactly this (single-user) case
rather than trying to match their production models' >100,000 positive
examples / 30,000+ hours of negative data: (1) a modest base detector, then
(2) a small personal "verifier" model trained on the actual user's voice,
which their reference notebook shows taking the false-accept rate from
unusable down to <1/hour.

**Stage 1 (base model) — done, `backend/wakeword_training/`:**
- `01_prepare_negative_speech.py` converts LibriSpeech dev-clean (openslr.org,
  fully open, no account — swapped in for the reference recipe's Common
  Voice 11, which turned out to be gated on HuggingFace and would have needed
  an account, contradicting the project's no-accounts preference) to 16kHz
  mono WAV.
- `02_generate_positive_clips.py` synthesizes "Jarvis" via Kokoro TTS across
  its 28 English (American + British) voices x 3 speeds = 84 clips — real
  acoustic diversity from voices already on this machine, smaller than the
  reference recipe's ~3400 (which used a multi-speaker interpolation TTS
  built for exactly this purpose), deliberately accepted since the verifier
  step is what actually drives accuracy for a single user.
- `data_prep.py` reimplements the handful of `openwakeword.data` primitives
  actually needed (file listing/duration filtering, foreground/background
  mixing at a random SNR, fixed-window stacking) rather than importing that
  module directly — it pulls a heavy, unmaintained dependency chain
  (speechbrain/torchaudio/acoustics/...) that doesn't import cleanly against
  this project's scipy version (`acoustics` needs the removed
  `scipy.special.sph_harm`). `openwakeword.utils.AudioFeatures` (the actual
  frozen feature extractor) has none of that baggage and is used directly.
- `03_train_base_model.py` computes features for ~2,000 negative clips (fma
  music + FSD50k noise + LibriSpeech speech, capped small — a couple hours
  of audio, nowhere near production scale, on purpose) and the 84 positive
  clips, trains a tiny 32-unit PyTorch FCN (mirrors
  `openwakeword/notebooks/training_models.ipynb`), and exports to ONNX.
  Two real bugs found and fixed along the way: `np.save` cannot overwrite a
  path that's still open as a memmap on Windows (POSIX allows it) — fixed by
  writing to a separate raw path and releasing the memmap handle first; and
  copying the reference recipe's fixed "downweight positives 10x" verbatim
  collapsed the model to a constant output that ignored its input entirely,
  because that heuristic assumes a dataset shaped like theirs (positive count
  comparable to negative count) — our positive set is far *smaller* than our
  negative set (84 vs ~2000), so stacking their 10x on our own ~23x natural
  imbalance produced a ~235x skew. Fixed with proper inverse-frequency class
  balancing off the real counts, still modestly favoring negatives (a factor
  of 2, not blindly inherited) — verified directly (loss curve alone wasn't
  enough evidence; confirmed predictions actually vary across inputs before
  trusting the eval numbers below).
- `04_evaluate.py` measures recall on held-out-style positive clips and the
  false-accept rate against ~1 hour of real, unrelated speech (the Santa
  Barbara Corpus test clip openWakeWord's maintainer hosts for exactly this).
  **Measured result: 89.3% recall, 41.4 false-accepts/hour.** The false-accept
  rate is genuinely too high for real use — but that matches the reference
  notebook's own reported result for their base model at this stage almost
  exactly ("very high... expected, as the model was trained on a very small
  amount of data"), before their verifier step fixes it. This is the base
  model behaving as designed, not a broken result.
- Downloaded corpora, computed features, and the trained model live in
  `backend/wakeword_training/data/` (~2.2GB), gitignored — not source, and
  the Common Voice/LibriSpeech data license (non-commercial) doesn't belong
  in a repo that might ever go public. Extra one-time deps (`soundfile` for
  FLAC decoding, `onnxscript` for `torch.onnx.export` on this torch version)
  are in `backend/wakeword_training/requirements.txt`, not the main
  `requirements.txt` — training-only, not a runtime dependency.

**Stage 2 (personal verifier) — blocked on the user, not code.**
`05_train_verifier.py` is written and ready: it needs 5-10 recordings of the
user actually saying "Jarvis" (`data/my_voice/positive/`) and 5-10 recordings
of unrelated speech (`data/my_voice/negative/`), both 16kHz mono WAV, then
trains a fast `scikit-learn` logistic regression and produces
`jarvis_verifier.pkl`. Not started — this is a live-microphone step no
amount of synthetic data or further code can substitute for.

**Not yet done, waits on stage 2 producing a good number:**
- Re-run `04_evaluate.py` with the verifier active and confirm the
  false-accept rate actually drops the way the reference recipe's demo did.
- Wire the validated `jarvis.onnx` + `jarvis_verifier.pkl` into
  `voice.py`/`config.py` as a selectable wake-word model (new config field,
  off/hey_jarvis by default — same OFF-by-default precedent as every other
  experimental voice feature) across all three wake/silence machines
  (`device.py`, `local_voice.py`, `satellite/`), mirror-don't-extract per the
  established convention.
- A real threshold-tuning pass against live speech, same caveat every voice
  milestone since Phase 10 has carried.
**Verify (not yet reached):** false-accept rate with the verifier active is
comparable to the reference recipe's <1/hour; saying "Jarvis" alone (no
"hey") reliably wakes the device without materially increasing false wakes
in normal room conversation.
