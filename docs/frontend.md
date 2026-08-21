# Frontend — HUD theme, tool badges, holographic orb

> Split out of CLAUDE.md — detailed reference for this subsystem. Content preserved verbatim from the original phase/milestone notes.

## UI redesign + tool-use transparency (Phase 12)

Two independent pieces landed together: a visual redesign of the login and chat screens, and surfacing which tools fired for each reply.

**UI redesign:** login (`frontend/app/login/page.tsx`) and chat (`frontend/app/page.tsx`) moved from plain Tailwind gray/blue to a cyan HUD theme — `Orbitron` (display) and `Share Tech Mono` (body) loaded via `next/font/google` in `layout.tsx`, exposed as `font-orbitron`/`font-hudmono` Tailwind utilities through a `@theme inline` block in `globals.css`. `globals.css` also adds a fixed scanline/vignette body background, `.glow-text`/`.glow-border` (cyan text-shadow/box-shadow), `.hud-corner` (clipped-corner panel shape), and pulse keyframes (`hud-pulse-slow`/`hud-pulse-fast`) driving the voice-state indicator dot. The push-to-talk Mic and Always-Listen buttons became icon-only (`MicIcon`/`EarIcon`/`SendIcon` inline SVGs in `page.tsx`) with a small colored status dot (`VOICE_DOT_CLASS`) replacing the old text-only voice state label. Purely visual — no behavioral change to auth, chat, or voice flows.

**Tool-use transparency:** each chat message bubble now shows a timestamp and, for Jarvis replies, small badges naming which tools were called to produce it (e.g. "⚙ web_search"). `agent.py`'s `_ChatState`/`ChatResult` gained a `tools_used: list[str]` field, appended to in `_process_tool_calls` and `resolve_approval` every time `_run_tool` actually runs a tool (not when a call is merely queued or denied) — threaded through `main.py`'s `ChatResponse.tools_used` and `frontend/lib/api.ts`'s `ChatResponse` type unchanged in shape otherwise. `page.tsx`'s `Message` type gained `time: number` (set via `Date.now()` at append time, not derived later) and an optional `tools?: string[]` populated only on the normal-reply path in `handleChatResponse` — reminders and error-fallback messages still get a `time` but never a `tools` array, since they don't go through the tool loop.

## JARVIS holographic avatar (Phase 25)

`frontend/app/components/JarvisOrb.tsx` — new canvas component. `frontend/app/page.tsx` — two-column layout, `handleSpeak` upgraded with Web Audio API, `orbAnalyser` state, derived `orbState`. `frontend/app/globals.css` — two new keyframe/class pairs for orb-container glow.

**Layout**: the page is now two columns. Left (220px, hidden below sm): `JarvisOrb` canvas + HUD readout rows (`SYSTEM · ONLINE`, `NEURAL LINK · ACTIVE`, etc., plus a dynamic `STATUS` row). Right: the existing messages panel. Voice console / image preview / input form remain at the bottom, spanning full width.

**Canvas drawing** (180px, 60fps rAF loop):
- 5 concentric rings at radii 42/60/80/102/122px, each rotating at its own speed/direction with dashed or solid strokes
- 20 ambient particles orbiting between the rings, distributed via golden-angle spread, angles stored in a `useRef` to persist across re-renders
- `ringAngles` also a `useRef` so ring positions don't jump on state transitions
- Core radial gradient that pulses based on state; crosshair and compass tick marks on ring D

**State-aware animation** (`orbState` derived from existing state, never a separate `setState`):
- `idle` — slow rotation, gentle 6% core breathe
- `thinking` (when `loading`) — 3× ring speed, ring C becomes 3 chasing arcs
- `speaking` (when `orbAnalyser !== null`) — 128 radial frequency bars burst from ring B, length/brightness driven by `AnalyserNode.getByteFrequencyData`
- `listening` (push-to-talk recording or wake-word `awake`) — circular oscilloscope on ring A, amber color, driven by `getByteTimeDomainData`

**Web Audio pipeline** (in `handleSpeak`): `HTMLAudioElement → createMediaElementSource → AnalyserNode (fftSize=256) → ctx.destination`. New `AudioContext` per playback, closed in `audio.onended` — never accumulates more than one live context.

No new npm packages. No backend changes.

## Frontend device-protocol tests (VISION.md Milestone Q)

The browser's speak-queue state machine (Milestone K's chunked-TTS protocol client) moved out of `page.tsx` into **`frontend/lib/speakQueue.ts`** — a plain TS class, no DOM/React, constructor takes two callbacks: `sendPlaybackDone` (the socket send) and `play(blob, onEnded) -> Stop` (playback; must call `onEnded` exactly once — natural end, failure, or stop). `page.tsx` keeps only wiring: the effect constructs one `SpeakQueue` per device-socket effect run, the `speak`/`speak_done`/`stop_playback` branches call `push`/`markDone`/`stopPlayback`, and the play callback wraps the existing `playWavBlob` (the stop function still pauses + manually fires `onended`, since `pause()` never does). The four old refs (`speakQueueRef`/`speakDoneRef`/`speakPlayingRef`/`deviceAudioRef`) and `pumpSpeakQueue` are gone.

**One deliberate behavior fix, not just a refactor**: `ws.onclose` now calls `speakQueue.reset()` — previously a `speak_done` flag could survive a socket drop and send a spurious `playback_done` to the *next* connection (which has no pending playback → server error message). `reset()` discards queued chunks and the flag but lets the in-flight chunk finish naturally (it's real reply audio; the server already idled that reply on disconnect).

**`vitest` is the first frontend test dep** — a deliberate, confined scope break from Phase 14's backend-only decision: pure logic only, no component/snapshot/DOM tests, no jsdom. `npm test` (= `vitest run`) in `frontend/`; tests colocated at `lib/speakQueue.test.ts` (9 tests): chunk ordering (one at a time, push order), `playback_done` exactly once after drain+`speak_done` in both arrival orders, `stop_playback` kills current audio + discards queue + suppresses `playback_done` (even with `speak_done` already seen) and the queue stays reusable, reconnect reset (stale `speak_done` cleared; clean state for the next connection). The harness drives playback manually — chunks "end" only when the test says so.

**Verified**: 9/9 vitest, `tsc --noEmit` clean, `next build` (static export) passes. Pre-existing lint errors in untouched files (jsx-no-comment-textnodes, set-state-in-effect — surfaced by the Next 16 eslint config) were left alone. **Live smoke of streamed voice + barge-in in the browser is still pending** — it needs a live mic session, same as Milestone K's outstanding real-acoustic tuning; do both together.

## Slash commands (VISION.md Milestone AW)

Typing `/` as the first character of the chat input opens a command menu above the input: three client-side built-ins, then every skill from the AH library as `/<slug>` (fed by `GET /skills`, fetched once on first trigger). `frontend/lib/slashCommands.ts` holds the pure logic — trigger detection (`/` at position 0 only; a space closes the menu because args are underway), prefix filtering, completion, built-in matching (`matchBuiltin` is exact: `/clear the couch` is a message, not a command) — vitest-tested at `lib/slashCommands.test.ts` (11 tests); `page.tsx` owns the popup rendering, keyboard handling, and dispatch.

**Keyboard**: ↑/↓ move the highlight, Tab/Enter complete into the input (completion appends a space, which closes the menu — the next Enter sends), Esc dismisses the menu via `stopPropagation` so the global Esc stream-interrupt (Milestone AU) never fires while the menu is open; the dismissal resets on the next keystroke.

**Built-ins run locally and never reach the backend**: `/help` renders the command list as a local Jarvis bubble (not saved to history), `/clear` empties the on-screen transcript only (a view reset — reload re-hydrates from `/chat/history`), `/settings` navigates. Built-ins win name collisions with skills. Typed while a turn streams, a built-in queues like any Milestone AU message and the drain runs it locally when the turn ends. An unmatched `/foo` sends as a normal message — a leading slash can be legitimate text.

Skill invocations (`/<slug> args`) are sent as normal chat and expanded server-side — see docs/tools.md "Slash invocation".

## Composer context chips (VISION.md Milestone BB)

The composer status row now carries three read-only runtime chips before the
existing voice-state chip:

- **Model** — `provider / resolved model`, using `/setup/status.llm` rather than
  the old hard-coded `default` suffix.
- **Origin** — Local or Tunnel for the current browser request. Telegram remains
  an agent/audit origin, but Telegram has its own composer and therefore does not
  render this web row.
- **Approvals** — On when the registry-derived host-mutation gate is populated.
  The tunnel tooltip also explains that remote-blocked tools stay blocked.

They are plain, non-focusable spans with informational `title` text: no links,
buttons, provider switching, or approval-mode toggle. The row wraps on narrow
screens so the longer resolved model cannot force the composer wider.

## Chat readability and composer ergonomics (VISION.md Milestone BC)

`MessageContent.tsx` renders assistant text with safe CommonMark/GFM:
`react-markdown` never uses `dangerouslySetInnerHTML`, `skipHtml` disables raw
HTML elements, and `remark-gfm` adds tables, task lists, strikethrough and
autolinks. Custom elements supply zinc-theme typography, horizontally scrollable
tables, external-link treatment, and fenced code blocks with language labels
and copy buttons. Assistant messages also expose a whole-reply copy action;
user messages remain literal text.

The composer is now a one-to-seven-line auto-growing `textarea`. Plain Enter
sends, Shift+Enter inserts a newline, IME composition never submits, and the
slash-command popup retains Enter/Tab/Escape priority. The picker, clipboard
paste, and drag/drop all select the first image and reuse the existing preview,
remove, and `POST /chat/image` flow; other attachment types are rejected.

On narrow screens the context chips stay on one horizontally scrollable,
scrollbar-free row. `.app-viewport` uses `100dvh` (with `100vh` fallback),
and `.composer-safe` applies left/right/bottom safe-area insets so installed
PWAs and mobile keyboards do not cover the input.

## Unified shell and accessibility (VISION.md Milestone BD)

Settings renders inside the same app shell as chat instead of a standalone
page. `app/components/useShellSurfaces.ts` holds the sidebar's status
surfaces — the Recent session list, Activity and Scheduled state, their
drawers, and every handler — moved verbatim out of `page.tsx`; the chat page
still owns everything live (device socket, timers, type-ahead queue) and
feeds events through the hook's setters. On Settings, Recent-click and New
chat write the `session` localStorage key and navigate to `/`; the sidebar's
connection dot reflects the page's existing `/health` fetch; sidebar timers
derive from the scheduled snapshot; the unsaved-changes bar offsets past the
sidebar on ≥sm and the content column adds mobile top clearance for the
hamburger.

`app/components/Overlay.tsx` is the one accessible dialog/drawer primitive.
The Activity and Scheduled drawers, the mobile sidebar, and the
capability-help modal (extracted to `HelpModal.tsx` — chat passes `onTry`
for tap-to-try; Settings omits it and examples render as text) all get:
a named `role="dialog"` panel, initial focus, a Tab trap, Escape to close,
focus returned to the opener, and body scroll lock. The trap decision is
pure logic in `lib/overlay.ts` (`trapTabTarget` + `FOCUSABLE_SELECTOR`),
vitest-tested in `lib/overlay.test.ts`. Overlay's Escape handler calls
`stopPropagation`, so closing any surface never triggers the chat page's
global Esc stream-interrupt — the precedence rule the slash menu
established. (Previously the drawers let Esc fall through to the interrupt.)

Sidebar nav highlighting is `usePathname`-driven with `aria-current="page"`
(the Chat entry was hardcoded active before), and the 1 Hz timer re-render
tick moved from `page.tsx` into Sidebar. Both shell pages start with a
skip-to-main link (`.skip-link`, visually offscreen until focused,
targeting `main#main`), `globals.css` adds a global `:focus-visible`
outline (`.field-calm` keeps its own treatment), and interactive sidebar /
drawer / help-modal controls meet 44px touch minimums — Recent and queued
rows only below `sm`, keeping desktop density.

## Dorm dashboard controls

The Chat dashboard surfaces the live native-voice stage (`transcribing`,
`thinking`, `synthesizing`, or `speaking`) and refreshes it every 1.5 seconds.
During a streamed text turn it adds a **Now doing** card with the active tool
or current phase, elapsed time, and a prominent **Stop response** control
(`Esc` remains the keyboard equivalent).

When Home Assistant is configured, the dashboard discovers its light entities
through authenticated `GET /room/lights` and presents direct on/off tiles. A
click calls the narrowly scoped authenticated
`POST /room/lights/{entity_id}/{on|off|toggle}` endpoint; it does not spend an
LLM turn. Its **Room setup** dialog guides the first-run path: connect Home
Assistant, confirm automatic discovery, then save an exact room phrase (such
as `gaming mode`) that directly controls all lights or one selected light
without an LLM turn.

The wizard seeds editable **Gaming**, **Study**, and **Sleep** starters. They
are deliberately basic (`on` for Gaming/Study and `off` for Sleep, targeting
all discovered lights by default) so the owner can customize the phrase,
action, and target later in Settings → Custom phrases.

`Ctrl+K` / `Cmd+K` opens the command palette. It provides fast access to the
composer, gaming mode, browser always-listening, stopping the current response,
and Settings. It filters as the user types and supports Up/Down/Enter keyboard
selection; `Esc` closes the palette before it can interrupt a reply. The room
card remembers its expanded/collapsed preference locally, offers 25/60/100%
brightness presets and **All off**, and distinguishes an empty Home Assistant
inventory from an unreachable Home Assistant service. The unified Stop action
cancels a streamed response, current browser audio, and the native PC's active
spoken reply when present.
