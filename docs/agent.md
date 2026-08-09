# Agent internals — provider switching, approval gating, vision, tool selection

> Split out of CLAUDE.md — detailed reference for this subsystem. Content preserved verbatim from the original phase/milestone notes.

## LLM provider switching

LiteLLM maps `LLM_PROVIDER` to the right model automatically:

| `LLM_PROVIDER` | Model used | Key needed |
|---|---|---|
| `claude` | claude-sonnet-4-6 | `ANTHROPIC_API_KEY` |
| `openai` | gpt-4o | `OPENAI_API_KEY` |
| `gemini` | gemini-1.5-pro | `GOOGLE_API_KEY` |
| `nvidia` | value of `NVIDIA_MODEL` | `NVIDIA_API_KEY` |
| `groq` | value of `GROQ_MODEL` | `GROQ_API_KEY` |
| `ollama` | value of `OLLAMA_MODEL` | none (local) |

`nvidia` routes through litellm's `nvidia_nim/<model>` prefix (`_resolve_model` returns `f"nvidia_nim/{settings.nvidia_model}"`), which defaults to `https://integrate.api.nvidia.com/v1` — NVIDIA's hosted catalog (Llama, Nemotron, Mistral, etc. served as an OpenAI-compatible API), not the self-hosted NIM container path; call sites also pass `api_base` explicitly (redundant with litellm's default, harmless). `nvidia_model`/`groq_model` are free-text Settings fields (like `ollama_model`) rather than fixed dropdowns since both catalogs are large and change often.

`groq` routes through litellm's `groq/<model>` prefix, no `api_base` override needed. Groq's LPU inference is dramatically faster for tool-calling than NVIDIA's free-tier NIM endpoint (measured ~1-2s vs ~380s) — worth trying first if local-CPU latency (see "Model / latency strategy" below) is the pain point and a cloud round-trip is acceptable.

`setup_llm()` in `agent.py` is called at app startup and pushes API keys into the environment so LiteLLM picks them up automatically.

## Approval gating (Phase 3)

`run_code`, `run_shell`, `write_file`, and `open_app` execute/mutate the host, so they pause for explicit user approval before running (like Claude Code's permission prompts) — `read_file`/`list_dir` are read-only and auto-run. `agent.py`'s tool-call loop is a resumable state machine (`_ChatState`, `_PendingApproval`, in-memory like the Gmail draft store) so a `/chat` request can pause mid-round on a risky call and resume from `POST /chat/approve`.

Milestone BB exposes this existing state read-only through authenticated
`GET /setup/status`: `llm.model` comes from `_resolve_model(settings)`;
`connection.origin` is Local/Tunnel data derived by `came_via_tunnel`;
`connection.remote_restrictions` says whether tunnel hard-blocking is effective;
and `approvals.enabled` reflects the registry-derived `_APPROVAL_REQUIRED` set.
This is display state only — it adds no model switch or gating toggle. Telegram
continues to pass `remote=True, origin="telegram"` directly into `agent.chat`;
because it does not use the browser composer, the HTTP status route only returns
local or tunnel.

## Vision/multimodal input (Phase 16)

Two pieces: `POST /chat/image` (multipart upload, attach an image in chat and ask about it) and a `screenshot` agent tool (approval-gated, same tier as `run_code`/`write_file`) so Jarvis can capture and look at the desktop itself. Both route to `ollama_vision_model` ("llava") instead of the main text model — `_resolve_model(settings, has_image=...)` in `agent.py` picks the model per-call. `tools/computer.py`'s `screenshot()` uses `mss` to grab the primary monitor and returns base64 PNG; `agent._append_tool_result` special-cases it to inject an `image_url` content block instead of literal tool-result text.

**Image-attached turns omit tools entirely** — both the API-level `tools`/`tool_choice` kwargs *and* the system prompt's tool-usage instructions. The instructions text was split out of `_BASE_SYSTEM_PROMPT` into a separate `_TOOL_INSTRUCTIONS` constant, only appended when `include_tools=True`. This took two attempts to get right: dropping just the API `tools` param wasn't enough — llava kept echoing tool-call-shaped JSON as plain text instead of describing the image, because the system prompt's prose ("Use screenshot to...", "call save_fact...") was still priming it even with no `tools` schema sent. Same reasoning Phase 7's `_maybe_summarize` already applies to its own no-tools completion call.

A second, unrelated confound surfaced during live testing: earlier broken test runs had caused the model to hallucinate `save_fact` calls with junk content (`greeting: hello`, `user_id: 123456`, etc.), and since facts are injected into every system prompt regardless of session, that kept confusing the model even after the prompt fix landed. Fixed by clearing the polluted facts — a data cleanup, not a code change; don't be surprised if facts look sparse going forward.

**Verified live** against the real running backend with llava on CPU (~2-4 min per round-trip): with a clean session and clean facts, the model correctly describes the attached image's actual content instead of hallucinating a tool call. Description *accuracy* itself is mediocre (llava on CPU misread some details in testing) — that's model quality, not a plumbing bug.

**Known related risk — fixed in Milestone U (see below):** the screenshot path dropped `tools` from the API call for the round that sees the captured image, but the system message from round 1 (built when tools were legitimately available, since the model needs them to decide to call `screenshot`) still carried the full tool-instructions text, so the same hallucination class could resurface there.

## Model / latency strategy (VISION.md Milestone G)

**Decision (2026-07-08, with the user):** stay **fully local** — no cloud/API routing. The desktop will get an **RTX 3060** (exact VRAM TBD), so the *latency* half of the constraint (one tool round ≈ 221s on the dev laptop's CPU) is a hardware fix, not a code one: an 8B/14B on a 3060 runs in seconds, and the code is identical (only `OLLAMA_MODEL` changes — a one-line swap when the card lands). This milestone therefore builds only the **portable, hardware-independent half: tool-selection reliability**, which a bigger GPU does *not* fix on its own.

**The problem it fixes:** every chat turn offered the model **all ~65 tool schemas** (`_TOOLS`), with heavily-overlapping descriptions — the root of the recurring "called `web_search` 3× instead of `read_page`" failure every tool-adding phase hit. A small local model can't reliably pick one of 65.

**Context-gated tool exposure** (`agent.py`, no new deps, no extra model round): a `_CORE_TOOLS` set (always offered: `web_search`, `read_page`, `save_fact`/`forget_fact`, the three reminder tools, and `run_task` — compound goals have no reliable keyword, so it stays core per the user) plus `_TOOL_GROUPS` (18 groups: email, calendar, tasks, notes, contacts, files, browser, documents, weather, spotify, github, finance, discord, system, screen, clipboard, image). `_select_tools(text)` returns core + any group whose keywords hit `text`; single-word keywords match **whole tokens** (via `re.findall(r"[a-z0-9']+", ...)` — so "art" never fires on "start", "pr" never on "prepare"), multi-word keywords match as a substring. Wired into `chat()` and `stream_chat()` where `kwargs["tools"] = _TOOLS` used to be — `_TOOLS` stays the source of truth the groups index into. Measured effect: a generic turn drops **65 → 8** tools offered, email → 12, files+docs → 16.

**`_gate_text(message, history)`** scans the current message **plus the last two user messages** from history (already loaded), so a follow-up ("reply to it" after an email turn) keeps the prior group's tools warm without any new state.

**Also:** sharpened the confusable descriptions in the web-vs-local cluster (`web_search` / `read_page` / `search_files`) so the model can tell "the internet" from "one URL" from "the user's local files".

**Accepted limitation:** keyword gating can miss a badly-phrased domain request; the always-on core (`web_search`/`read_page`) is the safety net and keyword lists are deliberately generous. This is a heuristic, matching the no-vector-store precedent. **Deliberately not done** (per the user's scope choice): no tool *merging* (the 7 `list_*` etc. stay separate), no cloud/API per-turn routing, no default `OLLAMA_MODEL` change. `run_task`'s autonomous sub-agent (`_run_autonomous_task`) still gets its own ungated subset — gating is the interactive chat path only.

**Tests:** `tests/test_tool_selection.py` (9 tests, pure-function — no model/DB) covers registry integrity (every tool in exactly one bucket, no orphans/typos), core-only for generic queries, per-group gating, whole-word false-positive guards, multi-word matching, and the warm-window follow-up. Full suite green.

**Target-model guidance for the 3060** (set `OLLAMA_MODEL` when the card is in hand): 12GB → `qwen2.5:14b-instruct` (Q4, ~9GB, strongest local tool-caller that fits) or `qwen2.5:7b-instruct` with headroom; 8GB → `qwen2.5:7b-instruct` / `llama3.1:8b` fully on GPU. A 14B spilling to CPU on an 8GB card would erase the speed win.

## Tool registry consolidation (VISION.md Milestone N)

Adding a tool used to touch five places in `agent.py` (schema in `_TOOLS`, prose in `_TOOL_INSTRUCTIONS`, group in `_TOOL_GROUPS`, plus optionally `_APPROVAL_REQUIRED`/`_REMOTE_BLOCKED`/`_describe_action`). Now **`backend/tool_registry.py` is the single definition site**: one `TOOL_DEFS` entry per tool (a frozen `ToolDef` dataclass) carrying the LiteLLM function schema, the usage sentence(s) for the system prompt, the Milestone G gating group (`"core"` = always offered), `requires_approval`/`remote_blocked` flags, and an optional `describe` fn for approval/audit text. `GROUP_KEYWORDS` (group → trigger keywords) lives there too; group *membership* derives from `ToolDef.group`.

`agent.py`'s `_TOOLS`, `_TOOL_INSTRUCTIONS`, `_TOOL_GROUPS`, `_CORE_TOOLS`, `_APPROVAL_REQUIRED`, `_REMOTE_BLOCKED`, and `_describe_action` are all **derived views** (comprehensions over `TOOL_DEFS`) — consumers (`_select_tools`, the chat loops, audit) are unchanged, and the tests that assert on those names needed no edits. **Dispatch is deliberately not in the registry**: implementations stay in `tools/__init__.py`'s TOOLS dict or `_run_tool`'s inline branches, same as before.

**Zero-behavior-change verification** (beyond the full suite): a throwaway script imported the HEAD `agent.py` alongside the registry-derived one and compared every constant — sets identical, all ~65 schemas dict-equal, `_TOOLS` order identical, all 18 describer outputs identical on sample args. The **one accepted cosmetic deviation**: `_TOOL_INSTRUCTIONS` sentence order now follows `TOOL_DEFS` order instead of the old hand-written paragraph order — verified a lossless permutation (same length, same word multiset, every sentence verbatim). Also verified the milestone's acceptance test literally: a dummy `ToolDef` added in one place propagated to every derived view including `_select_tools` output, then was deleted.

**Usage-sentence convention:** a `ToolDef.usage` of `""` means a cluster-mate's sentence already covers it (e.g. `list_inbox`'s sentence documents all four email tools; the sentence lives on the first tool of the cluster in `TOOL_DEFS` order).

## One round loop (VISION.md Milestone O)

`chat()`/`_run_rounds` used to duplicate `stream_chat()`/`_stream_rounds` almost line-for-line — Milestone J paid the tax when the remote-block branch had to land in both. Now **`_stream_rounds` is the only round loop**: `chat()` is `_collect_stream(stream_chat(...))`, where `_collect_stream` accumulates `token` events into the reply and maps `approval`/`done`/`error` events to a `ChatResult`. `resolve_approval`'s continuation (the fiddly part) got the same treatment — after `_process_tool_calls` drains the paused round's remaining calls, it finishes with `_collect_stream(_stream_rounds(state))`. `_run_rounds` is deleted; every future gating/audit/approval change lands in one place. Callers (`POST /chat`, `/chat/image`, `device.py`'s typed-`text` path, `_briefing_loop`) keep the same `ChatResult` interface; `evaluate_condition` and `_autonomous_task_loop` have their own loops and are untouched, and the three wake/silence machines deliberately stay mirrored (per-milestone decision, not re-litigated).

**Event enrichment this required** (additive — existing consumers read only known keys): `approval` events gained `session_id`/`tools_used`/`images`, `error` events gained `tools_used`/`images`, so `_collect_stream` can build a complete `ChatResult` without reaching into `_ChatState`. Note the crash-fallback `error` event `main.py`'s `/chat/stream` emits from its `except` block still has only `message`/`session_id` — it never flows through `_collect_stream` (generator exceptions propagate to `chat()`'s caller as before, → 502).

**Consequence:** every chat turn now issues streaming completions (`stream=True`), including image-attached turns and background loops — `conftest.fake_acompletion` already answered streaming calls (Milestone K), so the suite needed zero edits.

**Verified** (2026-07-10): full suite 149 passed with no test edits, plus a throwaway script driving the real app over HTTP — `POST /chat` paused on a gated `run_shell` with the right description, `POST /chat/approve` (approve) resumed through the new streaming continuation with `tools_used=["run_shell"]`, a second round-trip denied cleanly, and both assistant replies landed in history in order.

## Bounded `_PENDING` approval store (VISION.md Milestone S)

`_PENDING` (`agent.py`, in-memory approval store) was only ever `.pop()`ed on explicit approve/deny. An approval that was never answered — a browser closed after a `/chat/stream` approval event, a `/device` connection dropped mid-prompt — leaked its `_PendingApproval` (which holds the whole `_ChatState`, including the message list) forever, and its `approval_id` stayed resolvable indefinitely. Two-part fix, no background loop (matching the project's lazy-cleanup convention):

- **Lazy TTL.** `_PendingApproval` gained `created_at` (a `time.monotonic()` default). Both insert sites now go through `_add_pending()`, which first evicts entries older than `_PENDING_TTL_SECONDS` (1800s / 30 min — far beyond any real approval wait). `resolve_approval` **also** rejects an entry past the TTL even if no insert has swept it yet, so a stale `_ChatState` can never be resolved (the existing `ValueError` message already said "may have expired"). No new state, no reaper task.
- **Explicit device-disconnect cleanup.** `device.py handle`'s `finally` now calls `agent.discard_pending(conn.pending_approval_id)` (a new one-line public helper) when a connection with an outstanding approval drops — the common case, cleaned immediately rather than waiting for the TTL.

**Tests:** `test_agent_approval.py` — `discard_pending` idempotency, an expired entry rejected on resolve, and a new approval evicting a backdated one. `test_device.py::test_device_disconnect_drops_pending_approval` — a display device that receives an approval then closes without answering leaves `_PENDING` empty (polls briefly since `handle`'s `finally` runs on the TestClient portal thread). Full suite: **187 passed.**

## Ollama efficiency quick wins (VISION.md Milestone AE)

Two latency fixes for the local-CPU reality, no behavior change:

- **`keep_alive=-1` on every Ollama completion call.** Nothing set it before, so Ollama unloaded the model after its default 5 idle minutes and the next turn paid the full multi-GB reload on top of the round itself. A module constant `_OLLAMA_KEEP_ALIVE = -1` (never unload on idle; Ollama still evicts if a different model needs the memory) is added at all seven `if settings.llm_provider == "ollama":` sites alongside the existing `think=False` — the chat kwargs build, `_maybe_summarize`, `evaluate_condition`, `_autonomous_task_loop`, `_check_screen_condition`, `_check_system_condition`, and the transaction categorizer. Verified against the installed litellm that the kwarg survives `get_optional_params` and lands as `keep_alive` in the Ollama request body (same passthrough path as the proven `think` flag).
- **Cache-stable system prompt.** `_build_system_prompt` used to insert a second-resolution timestamp *before* facts and summary, invalidating Ollama's KV/prefix cache past that point on every turn. The date/time block now goes **last** and is minute-resolution (`isoformat(timespec="minutes")`), so the stable bulk — persona, tool instructions, facts, summary — stays reusable between turns. Position doesn't affect the model's relative-date resolution (Phase 9's requirement), and Milestone U's in-place `_TOOL_INSTRUCTIONS` strip still matches since the instructions block still directly follows the persona.

## Screenshot-round tool-instruction residue (VISION.md Milestone U)

Closes the "known related risk" the vision section flagged. The `screenshot` branch of `_append_tool_result` already switched to the vision model and popped `tools`/`tool_choice` for the round that sees the captured image, but `messages[0]` (the system prompt built in round 1, when tools were legitimately offered so the model could choose `screenshot`) still carried the full `_TOOL_INSTRUCTIONS` prose — which re-primes llava to emit tool-call-shaped JSON instead of describing the image, the exact failure `chat()`'s image path avoids by building its system prompt with `include_tools=False`.

**Fix:** the same branch now strips the tool-instructions block from the existing system message in place — `sys_msg["content"].replace("\n\n" + _TOOL_INSTRUCTIONS, "")`. Done as a string strip rather than an `await _build_system_prompt(session_id, include_tools=False)` because `_append_tool_result` is **sync** (making it async would ripple to all three call sites) and because `_build_system_prompt` joins `_TOOL_INSTRUCTIONS` as a discrete `"\n\n"`-delimited block, so the strip removes exactly it (no-op if already absent — e.g. a second screenshot in one turn). The base persona, date, facts, and summary blocks are untouched.

**Tests:** `test_agent_screenshot.py`'s approval test extended — after the screenshot image is injected, the vision round's system message no longer contains `_TOOL_INSTRUCTIONS` (nor the distinctive "Use screenshot to capture" phrase) while `"You are Jarvis"` remains. Full suite: **187 passed.** **Full behavioral confirmation (llava actually describing the screenshot instead of hallucinating a call) still needs `ollama pull llava`** — same live-model gap Phase 16/22 carry; fold into Milestone P.

## Completion wrapper + metrics (VISION.md Milestone AO)

Every `litellm.acompletion` call now routes through **`backend/llm.py`** instead of calling litellm directly — `acomplete(kwargs, context)` for non-streaming and `astream(kwargs, context)` for the one streaming site (`_stream_rounds`). The wrapper wall-clocks the call, pulls `response.usage`, and INSERTs an `llm_metrics` row (`context, model, latency_ms, prompt_tokens, completion_tokens, retried`); `context` is one of `chat|stream|task|heartbeat|sleep|monitor|setup` so metrics slice per call-site. `acomplete` also **retries once** on a transient provider error (`APIConnectionError`/`Timeout`/`InternalServerError`/`ServiceUnavailableError`) with a short backoff — a hiccuping Ollama no longer costs a whole turn; `astream` is never retried mid-flight (a partially consumed stream can't be replayed) and records latency-only unless a chunk carries usage.

Surfaced via `GET /metrics/llm` (recent rows + 24h aggregates: avg/p95 latency per context, tokens/day) and a read-only Settings panel beside the Security log. `agent.py` no longer imports `litellm`; the fake-completion fixture still patches `litellm.acompletion`, which the wrapper calls, so the suite needed no fixture changes.

**Eval harness (the Milestone P prerequisite):** `backend/evals/tool_selection.jsonl` (~21 prompt→expected-tool cases from the historically flaky classes — read_page-vs-web_search with a URL, weather, HA control, timers, memory saves, no-tool small talk) plus `backend/evals/run_evals.py`, a **CLI, not pytest** (it needs the live model): each case runs one real round through the real registry + `_select_tools` gating + `tool_choice=auto`, scores chosen-vs-expected, prints a table, and writes a timestamped JSON to `evals/results/` (gitignored) so P's before/after is a file diff. Pytest covers only the model-free scorer and the wrapper (`test_llm_metrics.py`).

## Agent self-planning for tasks (VISION.md Milestone AS)

`_autonomous_task_loop` (run_task's sub-agent) is a bounded round loop with no explicit plan — the model re-derives what's left from message history each round, which is where the documented multi-step tool-choice flakiness on a weak local model lives (HANDOFF.md's "looped without finishing"). AS adds the **TodoWrite pattern**: an `update_plan(steps)` tool the model calls to write a `{step, status}` checklist and mark items done as it goes, giving a small model external scaffolding to lean on instead of tracking state implicitly.

- **`update_plan` is deliberately not a `TOOL_DEFS` entry.** Its state (the checklist) lives on the loop, and single chat turns must never be offered it. `_UPDATE_PLAN_TOOL` is defined in `agent.py` and appended to the task loop's offered tools **only when `task_planning_enabled`**, then executed by an inline branch (like the taint gate) rather than through `_run_tool`. So it never appears in `_select_tools`/interactive chat, and a plan never touches conversation history (the task message list is already never persisted — Phase 40).
- **Surfacing:** the current checklist is the `update_plan` tool result (so it sits in the loop's context) and `_with_plan()` appends the worked checklist to the `task_result` (which flows to HUD/Telegram/devices as text for free). No dedicated live HUD widget — deferred as polish on an off-by-default measured feature (simplicity-first).
- **Measure-first, off by default.** `task_planning_enabled` (Settings → Advanced, read per task launch, no restart) is `False` = byte-identical to today: a plan adds rounds/tokens that are free on GPU but may cost more CPU wall-clock than the reliability buys. The decision to ship on CPU folds into P's re-baseline.
- **Eval:** `backend/evals/task_planning.jsonl` (6 compound read-then-write goals + the tool set each must call to complete) + `run_task_planning_evals.py` — a CLI (not pytest) that runs the **real** loop twice per case, planning off vs on, with `_run_tool` **stubbed to "OK"** (measures sequencing/follow-through with zero side effects; `update_plan` runs inline so the stub leaves planning intact), scoring completion as `expected_tools ⊆ tools called` and printing the off→on delta. `test_task_planning.py` (7 model-free tests: render, byte-identical no-op, registry/chat exclusion, plan recorded+appended, trace, flag-off unchanged, flag-off doesn't treat update_plan as a plan).

## Turn serialization + interrupted streams (VISION.md Milestone AU)

Nothing serialized interactive turns: two `/chat/stream` calls (two tabs, or web + Telegram simultaneously) ran two round loops concurrently over the same history — an unguarded interleave the HUD's disabled input merely hid. And a stream abandoned mid-reply (closed tab) silently lost the reply half: `stream_chat` saves the user message up front but the reply only at `done`.

- **`_TURN_LOCK`** (module-level `asyncio.Lock`) is held for the whole body of `stream_chat` — user-message save included, so history can't interleave — and re-acquired by `resolve_approval`'s continuation. An approval event ends the generator, so **the lock never waits on a human**. Autonomous loops (run_task, heartbeat, webhooks, sleep passes, `evaluate_condition`) have their own contexts and deliberately stay outside it; the briefing loop and Telegram go through `chat()` and serialize for free.
- **Consumers must `aclose()` the generator when they stop early** — a suspended generator holds the lock until GC otherwise. All three do: `_collect_stream` (finally), `main._hud_chat_stream` (finally), and `device._run_chat_streaming` (finally). The device speaker-only auto-deny moved to AFTER the stream is closed — `resolve_approval` re-acquires the lock, and calling it while the generator still held it would deadlock.
- **Interrupted-save is per-consumer** (what was *perceived*, not what was generated): `main._hud_chat_stream` tracks yielded tokens and, on `CancelledError`/`GeneratorExit` before a terminal event, saves the partial with the `" [interrupted]"` marker — same convention as Milestone K's voice barge-in save (which keeps its own spoken-sentences version in `device.py`, deliberately not unified). This turns both the stop button and the closed-tab case into coherent history.
- **The save must escape the cancel scope.** A real disconnect under uvicorn arrives as an anyio cancel-scope cancellation that re-cancels EVERY await in the frame — a plain `await memory.save_message(...)` in the except handler dies before the INSERT lands (found live: the first end-to-end disconnect probe left no row). The save runs as its own task (`asyncio.ensure_future`) with a shielded wait: the task is immune to the scope, and if the wait is re-cancelled the task still completes on the loop. The `aclose()`-driven `GeneratorExit` path (unit tests, `_collect_stream`) awaits it to completion deterministically.
- **Frontend (`page.tsx`):** the input never disables — Enter while a reply streams (or an approval is pending) queues the message as a visible chip; each turn's end auto-sends the next (drain effect on `loading`/`pendingApproval`). Tapping a chip reclaims its text into the input for editing (never clobbering a non-empty input). A **stop** control in the Processing indicator — or pressing **Esc** — aborts the fetch (`AbortController` → sse-starlette cancels the generator server-side); an abort is not rendered as a connection error.

**Tests:** `tests/test_turn_lock.py` — concurrent turns serialize (second turn's history writes land only after the first's), a pending approval does not hold the lock, a cancelled `_hud_chat_stream` saves `…[interrupted]` and the next turn proceeds, and closing an already-settled stream adds no extra row. `conftest.clear_pending` now also resets `_TURN_LOCK` per test.
