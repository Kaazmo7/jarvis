# Remote access — Cloudflare Tunnel, single-origin, PWA, Telegram bridge

> Split out of CLAUDE.md — detailed reference for this subsystem. Content preserved verbatim from the original phase/milestone notes.

## Remote access (Phase 5 / VISION.md Milestone C — Cloudflare Tunnel)

**Decision history:** Tailscale + `tailscale serve` was decided first (2026-07-08, explicitly with the user), then **revised the next day at the user's request to a public Cloudflare Tunnel at `https://jarvis.m4tthew.org`** — Tailscale's per-device app-install/sign-in was exactly the ceremony they didn't want, and the m4tthew.org zone was already on their Cloudflare account. The accepted trade-off, made informed: the JWT password is now the only gate in front of a shell-capable backend (mitigations below became mandatory), and TLS terminates at Cloudflare's edge (mic audio is plaintext there). Full setup/operations guide: **`REMOTE_SETUP.md`** at the repo root.

**Single-origin architecture** (unchanged by the pivot — it was built origin-agnostic) — `main.py` ends with a catch-all GET route serving the frontend's static export (`frontend/out/`, module constant `_FRONTEND_OUT` with the same `sys.frozen` fallback as `config.py`). Resolution mirrors `desktop/main.js`: exact file → `path + ".html"` (the export emits `login.html` etc.) → `404.html`, with a traversal guard. Consequences, all deliberate:
- **The backend keeps its localhost-only bind permanently** — `cloudflared` dials out from the same machine and is the only ingress. `--host 0.0.0.0` is never needed; don't add it.
- **No remote CORS entry** — remote requests are same-origin (frontend and API on one origin), so CORS never applies to them. `http://localhost:3000` stays in `CORS_ORIGINS` for `next dev`/Electron only.
- `apiBase()` (`frontend/lib/api.ts`) returns `window.location.origin` except on port 3000 (dev/Electron → `hostname:8000`). The `/device` URL derives from it, so `https://jarvis.m4tthew.org` becomes `wss://jarvis.m4tthew.org` automatically.

**Cloudflare's ~100s quiet-connection timeout vs. minutes-long silent chat rounds** — handled by library defaults, no code: `sse_starlette`'s `EventSourceResponse` pings every 15s (`/chat/stream` doesn't override it) and uvicorn's websockets implementation protocol-pings every 20s (`ws_ping_interval` default, `websockets` package installed). If a proxied stream is ever observed dropping mid-round, the fallback is a periodic `{"type":"ping"}` send in `device.py` under the per-connection lock — don't add it preemptively.

**Hardening that landed with this:** `/auth/login` is rate-limited **5/minute** — it was the only unlimited endpoint and is now the public brute-force surface. The shared slowapi limiter moved to `backend/ratelimit.py` and keys on **`CF-Connecting-IP`** (falling back to remote address) because behind cloudflared every request reaches uvicorn from 127.0.0.1, which would collapse all buckets into one. Production run is `python run_packaged.py` (uvicorn, no `--reload`, 127.0.0.1:8000); `ACCESS_TOKEN_EXPIRE_MINUTES=43200` (30 days) in `.env`; strong secrets via the existing Settings → secure-credentials flow (`POST /setup/secure`) — **mandatory before the DNS record exists**, and rotating the password there also rotates the JWT secret, logging out every device.

**Accepted notes:** `/docs`/`/openapi.json` are publicly reachable (unauthenticated FastAPI defaults — API shape only, every real endpoint still requires auth). The process-global wake-word model (`device.py`'s documented limitation) is now practically reachable — only one device should stream mic at a time. Jarvis is only up while this PC runs both the backend and the cloudflared Windows service.

## Telegram bridge (VISION.md Milestone W)

`backend/telegram.py` — a lifespan long-poll loop (started by `main.py` only
when `TELEGRAM_BOT_TOKEN` is set; token change requires restart) that answers
incoming Telegram messages through `agent.chat()`. This is the
**security-improving remote transport** (see VISION.md W): long polling means
every connection is outbound, so the localhost-only bind and single-ingress
rules are untouched — no webhook, no new endpoint, no public URL. With it, the
tunnel becomes optional for day-to-day remote use.

- **Allowlist:** `TELEGRAM_CHAT_ID` (Settings, no restart). Blank = incoming
  messages never reach the agent; the bridge replies only with the sender's own
  chat id as a setup hint. Non-matching chat ids are ignored with a log line.
- **Remote origin:** chats run `remote=True, origin="telegram"` —
  `_REMOTE_BLOCKED` refuses shell/file/surveillance tools exactly as for tunnel
  requests, honoring `remote_tool_restrictions`, audited as `blocked-remote`.
- **Approvals:** no approve/deny UI on this channel — approval-gated tools are
  auto-denied with the description folded into the reply (the speaker-only
  device pattern from `device.py._deliver`).
- **Deliverables:** a module-level `_EventForwarder` (duck-types the websocket
  `send_json` interface) subscribes to `events.py` while a chat id is
  configured, so reminders/briefings/task results push to Telegram too;
  re-subscribes each poll iteration in case a failed send got it dropped.
- Replies split at 4,000 chars (Telegram's 4,096 hard cap). `telegram._api` is
  the single HTTP choke point (httpx, mirrors `tools/github.py`) — tests fake
  it; `tests/test_telegram.py` covers allowlist, remote-block, auto-deny,
  forwarding, and splitting.
- **Setup:** create a bot with @BotFather → paste the token in Settings →
  message the bot once → it replies with your chat id → paste that in Settings.

## Webhook ingress (VISION.md Milestone AL)

`POST /hooks/{name}` — the first way an *external* system (a Home Assistant
automation, a GitHub webhook, an IFTTT/Tasker call) can trigger Jarvis, closing
the "only time/voice/chat/monitors can poke it" gap. This is the deliberate
exception to the Telegram section's "no webhook" stance: the containment below
is what makes a public POST endpoint acceptable while the localhost-only bind
and single-ingress rules otherwise stand.

- **Per-hook tokens, not the JWT.** A hook is a row in the `webhooks` table
  (name, SHA-256 token hash, prompt template, enabled). The bearer token is
  returned exactly once at creation (`POST /webhooks`, JWT-authed, Settings UI);
  a leaked hook token can fire only its one hook, never the app. `/hooks/{name}`
  is the only non-JWT route besides `/health` and `/auth/login` — a missing or
  disabled hook 404s, a bad token 401s and is audited (`tool=webhook`,
  `status=rejected`).
- **Contained turn.** Firing renders the template with the size-capped
  (`MAX_BODY_CHARS=2000`) request body — `{payload}` marker or appended — and
  runs it through the **heartbeat-style mini loop** (`webhooks.py`): ungated
  tools only, zero conversation-history rows. Crucially the taint gate starts
  **CLOSED** (`tainted=True`), because the payload is attacker-controlled: the
  egress tools (read_page/web_search) are refused from the *first* round, so a
  prompt-injection payload can't turn a hook into an exfiltration primitive.
- **Fire-and-forget + AG delivery.** The POST returns `202 Accepted`
  immediately; the turn runs in the background (an HA automation must not block
  on a multi-round LLM loop). Any non-empty result is delivered as a due-now
  reminder + `events.notify()` — the exact Milestone AG/AJ path, so it reaches
  the HUD, display devices, Telegram, and idle speakers with no new plumbing.
- **Setup:** Settings → Webhooks → name + prompt template → copy the token
  once → have the external system `POST /hooks/<name>` with
  `Authorization: Bearer <token>`. `tests/test_webhooks.py` covers token
  verification, the first-call egress refusal, delivery, and CRUD.

## PWA wrapper (Phase 8 — done via Milestone C)

Deferred until remote access existed (a phone can't install something pointing at `localhost`); landed with Milestone C. `frontend/public/manifest.json` (standalone display, `#02060f` background/theme matching the HUD), generated orb icons in `frontend/public/icons/` (192/512/512-maskable/apple-touch-icon — PIL-generated, replacing the stock-favicon gap for the PWA surface; the `.ico` itself is still stock), and `layout.tsx`'s `metadata.manifest`/`appleWebApp`/`icons.apple` plus a `viewport` export for `themeColor`. **Minimal service worker** (`frontend/public/sw.js`, registered by the `app/sw-register.tsx` client component in the root layout): the Milestone C plan guessed no SW was needed, but in practice browsers wouldn't offer install without one, so it exists purely to satisfy the install criteria (a pass-through `fetch` handler, **no caching** — offline Jarvis is meaningless since the backend is then unreachable). One iOS gotcha worth remembering: "Add to Home Screen" only appears in **Safari** (never Chrome/Firefox on iOS), and a service worker doesn't change that.
