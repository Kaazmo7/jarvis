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
