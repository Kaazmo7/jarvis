# Tools — email, browser, screen, files, smart home

> Split out of CLAUDE.md — detailed reference for this subsystem. Content preserved verbatim from the original phase/milestone notes.

## Email provider pattern (Phase 2)

Abstract base class `EmailProvider` in `tools/email/base.py`. Each provider implements:
`list_inbox()`, `read_email()`, `draft()`, `send()`.
`tools/email/gmail.py` is the Gmail implementation (stdlib imaplib/smtplib, app password auth).
`tools/email/__init__.py` builds the active provider from config and exposes async tool wrappers — agent never touches provider-specific code.

## Browser-level tool (Phase 17)

`tools/browser.py`'s `read_page(url)` fetches a URL and returns its readable text (script/style stripped, whitespace-collapsed, truncated at 8000 chars — same convention as `computer.py`'s `read_file`). Registered in `tools/__init__.py` and `agent.py`'s `_TOOLS`/`_TOOL_INSTRUCTIONS`, ungated (not in `_APPROVAL_REQUIRED`) — confirmed with the user, since it's read-only and no more capable than `web_search`, just deeper into one page.

Because it's ungated and the URL is model-chosen, `_is_safe_url` rejects non-http(s) schemes and resolves the hostname to refuse loopback/private/link-local targets (e.g. `localhost`, `127.0.0.1`) before fetching — a boundary check on a new network-facing input source, not speculative hardening.

**Verified directly** (bypassing the LLM, per the project's standard convention): a real fetch against `https://example.com` returned actual page text; `http://localhost:8000/health` was correctly refused. **Live end-to-end through chat reproduced the existing Known Issue** (`llama3.1:8b`'s unreliable tool-call judgment, documented in `HANDOFF.md`) rather than a new bug — asked twice, including once naming `read_page` explicitly, and the model called `web_search` three times both times instead, exhausting the round budget. The tool itself works; getting the *current* text model to reliably choose it is the same pre-existing, already-accepted limitation every other tool added since Phase 3 has run into.

## Screen monitoring (Phase 22)

Two new tools in `agent.py` — `watch_screen` (approval-gated) and `clear_screen_watch` (inline, ungated) — plus a background asyncio loop started from `main.py`'s `lifespan()`.

**`_SCREEN_WATCH`**: module-level `dict | None` in `agent.py` storing `{condition, interval_seconds, last_checked}`. One watch at a time, in-memory only (lost on backend restart — same accepted limitation as `_PENDING`). `_set_screen_watch()` wraps the single `global` assignment so the SyntaxError from multiple `global` declarations in different branches is avoided.

**`_screen_monitor_loop()`**: asyncio coroutine that sleeps 10s between ticks, checks whether enough time has elapsed since `last_checked`, then captures a screenshot via `tools.computer.screenshot` and calls `_check_screen_condition()` (a direct `litellm.acompletion()` call with the vision model, same `_resolve_model(settings, has_image=True)` path Phase 16 uses). On a YES answer it clears the watch and fires `memory.create_reminder()` with `fire_at=datetime.now().isoformat()` — the existing `/reminders/due` polling loop delivers the alert with zero new endpoints or frontend changes.

**Minimum 300s interval** — hard floor enforced in both `_describe_action()` (so the approval prompt shows the real value) and `_run_tool()`. Vision on CPU takes 2–4 min; a shorter interval would queue up checks faster than they complete.

**One-shot semantics**: the watch fires once, then clears itself. The user sets another watch explicitly if they want continued monitoring — no repeated-alert complexity.

**`watch_screen` is approval-gated** (added to `_APPROVAL_REQUIRED`): it starts persistent background desktop surveillance, same reasoning as `screenshot`. `clear_screen_watch` is not gated — safe, non-destructive, handled inline like `cancel_reminder`.

**Live vision test blocked by missing model**: `_check_screen_condition()` was verified to reach the Ollama API correctly (screenshot captured, Pillow image conversion succeeded); the call fails because no vision model (`llava`) is pulled — the same pre-existing gap as Phase 16's `screenshot` tool. `ollama pull llava` is required before screen monitoring will fire alerts in practice. Tests cover the state machine fully without a real model (fake_acompletion).

## Local file search / document Q&A (Phase 23)

Two new tools in `tools/document.py`, registered in `tools/__init__.py`, dispatched via the TOOLS registry — same pattern as `read_file`/`web_search`/`read_page`. Both ungated (read-only).

**`search_files(query, directory=None)`**: `pathlib.rglob` + `re.search` content search across text files (`.txt .md .py .js .ts .json .yaml .yml .csv .log .xml .html .rst .toml .ini .cfg` and common code extensions). Skips files > 1 MB and excludes `.venv`, `.git`, `node_modules`, `__pycache__`, `dist`, `build` directories. Returns up to 10 matching files, up to 3 snippets per file (file path + line number + 120-char snippet). `directory` defaults to `get_settings().file_search_root` — a new `file_search_root: str = str(Path.home())` setting in `config.py`, overridable via `FILE_SEARCH_ROOT` in `.env`. Skipping PDFs is intentional — those go through `read_document`.

**`read_document(path)`**: reads any file, extracting text via `pypdf` when the extension is `.pdf` (pages joined with `\n\n`), plain text read otherwise. Truncates at 8000 chars (same `_MAX_READ_CHARS` convention as `read_file`). `pypdf` is pure Python — no native extensions, works on Windows/Python 3.12.

**No new test file**: per Phase 14's convention, `tools/` filesystem implementations are out of automated pytest scope. Direct verification was done via throwaway script; 39/39 existing tests pass.

**Milestone AB adds a semantic complement:** `read_document` also indexes what it read into the vector store (when `SEMANTIC_MEMORY_ENABLED`), and a `recall_memory(query)` core tool searches notes/facts/read-documents by meaning. The keyword `search_files` path above is untouched. See docs/memory.md "Semantic memory".

## Browser automation (Phase 24)

`tools/browser_automation.py` — 6 tools over a persistent Playwright session, approval-gated (all except `browser_close`).

**Module-level state, not `@lru_cache`**: the browser session needs to be teardownable via `browser_close`. Three module-level globals (`_playwright_instance`, `_browser_instance`, `_page_instance`, all `None` initially) with `_ensure_page()` lazy-initializing on first use — same pattern as `_SCREEN_WATCH` in `agent.py`.

**Sync Playwright + `asyncio.to_thread`**: Playwright's sync API fits the existing tool pattern (all tools use sync implementations wrapped in `asyncio.to_thread`). No async-API context-manager complexity needed.

**`headless=False`**: visible browser — appropriate for a personal desktop tool. The user can see what Jarvis is doing.

**Tools:**
- `browser_navigate(url)` — `page.goto(url, wait_until="domcontentloaded", timeout=15000)`
- `browser_click(selector)` — CSS selector click
- `browser_fill(selector, value)` — fills a text input
- `browser_submit()` — presses Enter (submits the currently focused input)
- `browser_get_text()` — `page.inner_text("body")`, truncated at 8000 chars
- `browser_close()` — closes browser, stops playwright, resets all 3 globals to None

**Approval gating**: `browser_navigate`, `browser_click`, `browser_fill`, `browser_submit`, `browser_get_text` are all in `_APPROVAL_REQUIRED`. `browser_close` is not — safe cleanup, same reasoning as `clear_screen_watch`.

**`browser_fill` approval description shows the selector, not the value** — avoids surfacing potentially sensitive text (passwords, etc.) in the approval prompt.

**One-time setup** after `pip install -r requirements.txt`:
```
cd backend
.venv\Scripts\playwright install chromium
```
Downloads Chromium browser binaries (~150 MB). Not automated; same convention as `piper.download_voices` / `ollama pull`.

**Test**: `test_browser_navigate_requires_approval` added to `test_agent_approval.py` (1 new test, 40/40 total). Per Phase 14's convention, no test file for `tools/browser_automation.py` itself (network/subprocess-heavy). Verified directly: `browser_navigate("https://example.com")` opened a visible Chromium window, `browser_get_text()` returned the page text, `browser_close()` closed it cleanly.

## Smart-home control (VISION.md Milestone H)

Home Assistant (HA) integration — the iconic "turn off the lights" capability. `backend/tools/homeassistant.py` mirrors the `tools/github.py` REST template exactly (`httpx.AsyncClient`, Bearer token, `_NOT_CONFIGURED` string, `httpx.HTTPError` → friendly message; no new deps). Idle until configured — same convention as Spotify/Discord/GitHub.

**Config:** `homeassistant_url` + `homeassistant_token` (a long-lived access token from the HA profile page) in `config.py`, editable in Settings (`_FIELDS` entries in `setup_api.py`, a "Home Assistant" section in `frontend/app/settings/page.tsx`, and a `homeassistant.configured` status pill). `_config()` reads both, strips a trailing slash off the URL, returns `None` (→ `_NOT_CONFIGURED`) if either is blank.

**Five semantic tools** (chosen over one generic `ha_call_service` so a small local model picks them reliably — consistent with Milestone G): `list_devices(domain?)` (`GET /api/states`, filtered to controllable domains `light/switch/fan/climate/cover/lock/media_player/input_boolean`, capped at 60 so a big house doesn't blow context — this is how the model learns entity_ids), `get_device_state(entity_id)`, `control_device(entity_id, on|off|toggle)`, `set_temperature(entity_id, temperature)`, `set_brightness(entity_id, brightness_pct)`. `control_device` posts to HA's **generic `homeassistant.turn_on/turn_off/toggle` services**, which dispatch to the entity's real domain — so one tool covers lights/switches/fans/etc.

**Ungated** (not in `_APPROVAL_REQUIRED`, no `_describe_action` entries) — deliberate, per the user: on speaker-only voice/satellite devices approval-gated tools are auto-denied (`device.py._deliver`, `local_voice.py`), so gating `control_device` would break the hands-free "hey jarvis, turn off the lights" use case that is the whole point. Low stakes for lights/switches. Reads are ungated too. Revisit only if high-stakes devices (smart locks/garage) are added later.

**Wiring** is the standard tool-add checklist: registered in `tools/__init__.py` (dispatch is automatic via `_run_tool`'s catch-all `TOOLS[name](**args)` — no inline branch), schemas in `agent.py`'s `_TOOLS`, usage text in `_TOOL_INSTRUCTIONS`, and a **`smart_home` group in `_TOOL_GROUPS`** (required — Milestone G's `test_registry_integrity` fails on any unbucketed tool). Tests: `test_tool_selection.py` extended (registry integrity + a "turn off the living room lights" gating assertion); no test file for `homeassistant.py` itself (network I/O, out of pytest scope per Phase 14, same as Spotify/Discord/GitHub).

**Live end-to-end is deferred until an HA instance exists** — the user will stand one up. Until then the tools return `_NOT_CONFIGURED`; the true acceptance test ("turn off the office light" actually toggling a physical device) runs once the URL+token point at a real HA.

## Zero-LLM quick commands + custom voice phrases (VISION.md Milestone BO)

`backend/quick_commands.py` is a deterministic bypass, not a tool — it pattern-matches the raw message text and calls a tool function directly, with no model round-trip. It's hooked into `agent.stream_chat()` right after the user message is saved but before any LLM call, which is the single choke point chat, `/chat/stream`, satellite devices, and the native voice loop all already funnel through — so a typed `/timer 5` and a spoken "set a five minute timer" (after "hey jarvis") hit the exact same matcher for free. Anything that doesn't match falls through to the normal chat path unchanged.

**Built-in patterns:** timers (`/timer 5`, "set a timer for 5 minutes", "set a 20 minute timer for the oven", list/cancel — see `tools/timers.py`) and lights/switches (`/lights off`, "turn off the lights", "turn on the kitchen lights", "turn the living room lights off" — via a new `tools.homeassistant.find_and_control(name, action)` that fuzzy-matches a spoken/typed name against entity friendly_name/entity_id and controls every match; kept separate from the model's own `list_devices` → `control_device(entity_id, ...)` path, which already has an exact id).

**Scope is deliberately narrow and enforced by a test, not a runtime check:** only tools already ungated (not in `agent._APPROVAL_REQUIRED`) and not remote-blocked in `tool_registry.py` are eligible, since this bypasses the approval state machine and the taint gate entirely — `tests/test_quick_commands.py::test_quick_command_tools_stay_ungated_and_remote_allowed` asserts it. Anything that mutates the host, reads sensitive data, or needs judgment belongs in the normal tool-calling path.

**Custom phrases** extend this beyond fixed patterns for things that will never be generic enough to hardcode — "daddy's home" → turn on the lights matching "govee". Stored in the `custom_phrases` SQLite table (`memory.py`: `create_custom_phrase`/`list_custom_phrases`/`find_custom_phrase`/`delete_custom_phrase`), matched by exact normalized text (lowercased, whitespace-collapsed, trailing punctuation stripped) — checked first, before the built-in patterns. Managed via `backend/phrases_api.py` (`POST`/`GET`/`DELETE /phrases`, auth'd) and a Settings → Automation "Custom phrases" panel; the model never authors one — the whole point is a trigger that never reaches the LLM in the first place.

A quick-command match still saves the assistant reply to history and logs the audit entry the same as a normal ungated tool call (`tools_used`/`tool_details` populated on the `done` event), so the HUD's per-message tool badge and the security log both show it happened, same as any other tool call.

## Voice timers (VISION.md Milestone Y)

"Set a 5-minute timer" — table stakes for a voice assistant. `backend/tools/timers.py`: `set_timer(duration_seconds, label)`, `cancel_timer(timer_id)`, `list_timers()` — all ungated, registered as a `timers` group (keywords: timer/timers/countdown).

**In-process, no DB** — one `asyncio.Task` per timer in a module-level `_timers` dict (the `_PENDING` precedent); a timer that doesn't survive a backend restart is acceptable, reminders stay the durable option. Firing publishes `{"type":"timer_done", id, label, message}` through `events.publish()`; `set_timer`/`cancel_timer` publish `timer_set` (with `ends_at` + `duration_seconds`) / `timer_cancelled` so the HUD can track state. If nothing is connected when a timer fires the event is lost by design — no offline buffer for something ephemeral.

**Delivery is entirely the existing event fan-out:** display devices and the HUD get the typed events pass-through (the HUD renders countdown pills from `timer_set`, ticking client-side at 1 Hz, plus a notification and chat line on `timer_done`); Telegram's `_format_event` gained a one-line `timer_done` case; speaker devices get the chime spoken via Milestone AJ's announcer (docs/device-protocol.md) — there is no separate chime asset or path.

**The model converts spoken durations to seconds itself** (usage text says so) — no duration-string parsing in the tool; nonpositive durations are rejected with a plain message. Tests: `tests/test_timers.py` (publish/fire, cancel-stops-fire, list-remaining, unknown-cancel, nonpositive rejection; real 1-second timers, not mocked clocks).

## Skills library (VISION.md Milestone AH)

Procedural memory as plain markdown: how the user likes a recurring task done ("my weekly summary format", "steps to file rent"), one `.md` file per skill in a user-visible, gitignored `skills/` dir at the install root (`config.install_root()`). Each file's first non-empty line is a short "when to use this" description; the rest is the procedure. `backend/skills.py`, no DB — the files *are* the store, hand-editable and inspectable.

**Three tools, split by mutation risk.** `read_skill(name)` is a **core** tool (always offered) so the model can load a matching skill's steps mid-turn. `list_skills()` and `write_skill(name, content)` sit in a keyword-gated `skills` group (keywords: skill/skills). `write_skill` is **approval-gated AND remote-blocked** — a skill's first line is injected into every system prompt (see below), so remote authoring would be a persistent prompt-injection vector; it's reasoned like `write_file`. `read_skill`/`list_skills` are read-only and remote-allowed (loading a saved procedure from the phone is legitimate).

**Titles-in-prompt retrieval.** `skills_prompt_section()` lists every skill's name + description in the system prompt (behind `include_tools`) so the model knows what exists and calls `read_skill` to load the full steps before acting — never guessing the procedure. The section is stable across turns, so it stays in Ollama's prompt cache (Milestone AE) and only changes when a skill is added or edited. This is the pre-embeddings tier: semantic retrieval over skill *bodies* (Milestone AB) is a later optimization for when the library outgrows a prompt-sized list, not a prerequisite — which is why AH was pulled forward off AB.

**Safety.** `_slug()` lowercases and strips to `[a-z0-9-]`, so filenames are stable (read_skill(name) matches what list_skills reported) and path traversal is impossible (`../../etc/passwd` → `etcpasswd`). Self-authoring stays an explicit request-time offer after a successful task — never silent. Tests: `tests/test_skills.py` (round-trip, unslugged read, update, prompt section, heading-marker strip, missing/empty/invalid, slug traversal, registry gating, keyword group).

**Slash invocation (VISION.md Milestone AW).** A chat message of the form `/<slug> args` that matches a skill file is expanded by `skills.expand_slash()` in `agent.stream_chat` before the LLM call: the skill body is injected directly into the LLM-facing text (skipping the `read_skill` tool round — a real cost on local CPU, and it sidesteps tool-call flakiness), with the rest of the message as the user's input for the skill. History keeps the original `/slug args` text the user typed. The mechanism is origin-agnostic (a Telegram user typing `/slug` gets it too); the UI affordance — the HUD popup fed by `GET /skills` (auth'd, `main.py`) — is HUD-only (see docs/frontend.md "Slash commands"). Non-matching slash messages pass through untouched as normal chat.
