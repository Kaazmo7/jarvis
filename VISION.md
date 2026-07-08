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
- Phase 8's PWA rode along (manifest + icons, no service worker) — the phone
  gets a home-screen app, which was the whole point of deferring it until now.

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

## What NOT to do

- Don't add a queue/broker, an ORM, or a plugin framework — existing patterns
  (TOOLS dict, asyncio tasks, aiosqlite) scale fine for one user.
- Don't rewrite `agent.py` into the Core boxes preemptively — extract pieces
  only when a milestone forces it (B will).
- Don't touch the personality prompt — the "traits, not movie quotes" decision
  (Phase 7) is deliberate and confirmed good.

## Loose ends carried over (still true from HANDOFF.md)

- Electron installer rebuild (stale frontend; new PyInstaller `--collect-all`
  flags needed; torch now bloats it — consider excluding image gen from the
  bundle).
- Spotify/Discord/GitHub need credentials in Settings for live use.
- Phase 11 (bare "Jarvis" wake word) — custom model training, still deferred.
- Local-CPU reality: one tool-schema-laden qwen3:8b round ≈ 3.5 min (measured
  221s). Everything above gets dramatically better on GPU or an API model.
