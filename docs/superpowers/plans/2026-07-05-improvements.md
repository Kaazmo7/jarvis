# Jarvis Improvements — Phases 26–29

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix a confirmed browser-automation bug, fill two feature gaps (delete_task + streaming), and clear out dead/misleading config.

**Architecture:** Four independently shippable phases. Each phase produces working, tested software on its own. Implement in order (26 → 27 → 28 → 29); earlier phases are prerequisites for later ones only where noted.

**Tech Stack:** Python 3.12, FastAPI, LiteLLM, aiosqlite, pytest-asyncio, Next.js/TypeScript, sse-starlette (Phase 29 only).

---

## File map

| File | Changes |
|---|---|
| `backend/agent.py` | Phase 26.1: `_MAX_ROUNDS=6`; Phase 27: `delete_task` dispatch + schema + instructions; Phase 28: remove `export_memory_md` call; Phase 29: add `_StreamedToolCall`, `_StreamedFunction`, `_stream_rounds`, `stream_chat` |
| `backend/memory.py` | Phase 27: add `delete_task()` |
| `backend/config.py` | Phase 26.2: fix ollama_model default; Phase 26.3: remove `refresh_token_expire_days`; Phase 26.6: add 4 wake-word tuning settings |
| `backend/main.py` | Phase 26.3: remove dead setting reference; Phase 26.6: read wake-word constants from settings; Phase 29: add `/chat/stream` endpoint |
| `backend/voice.py` | Phase 26.6: remove module-level `WAKEWORD_THRESHOLD` constant |
| `backend/requirements.txt` | Phase 26.4: remove pyinstaller; Phase 29: add sse-starlette |
| `backend/requirements-build.txt` | Phase 26.4: create with pyinstaller |
| `.env.sample` | Phase 26.3: remove `REFRESH_TOKEN_EXPIRE_DAYS`; Phase 26.5: add `OLLAMA_VISION_MODEL`; Phase 26.6: add 4 wake-word tuning entries |
| `backend/tests/test_agent_chat.py` | Phase 26.1: update `test_chat_round_exhaustion_fails_clean` + add `test_chat_four_tool_rounds_succeeds`; Phase 27: add `test_delete_task_*` |
| `backend/tests/test_memory.py` | Phase 27: add `test_delete_task_*` |
| `frontend/lib/api.ts` | Phase 29: add `StreamEvent` type + `streamMessage()` generator |
| `frontend/app/page.tsx` | Phase 29: replace `sendMessage()` call with streaming loop |

---

## Phase 26 — Bug Fixes & Cleanup

All tasks in Phase 26 are independent of each other. Run `cd backend && pytest` after any change to verify nothing regressed.

---

### Task 26.1 — Fix `_run_rounds` 3-round limit (browser automation bug)

**Files:**
- Modify: `backend/agent.py` — add `_MAX_ROUNDS` constant, update `_run_rounds` condition
- Modify: `backend/tests/test_agent_chat.py` — update exhaustion test + add success test

**Background:** `_run_rounds` uses `while state.rounds_done < 3`. Each LLM completion that produces tool calls consumes one round. A 3-step browser task (navigate → fill → submit) uses rounds 1, 2, 3. After the user approves round 3's tool, `resolve_approval` calls `_run_rounds` with `rounds_done=3` — `3 < 3` is False, the loop never executes, and the hardcoded failure message is returned even though all tools succeeded. Fix: raise the limit to 6.

- [ ] **Step 1: Add `_MAX_ROUNDS` constant to `agent.py`**

Find the existing block of module-level constants near line 958:
```python
_KEEP_RAW = 20  # matches memory.get_history's default limit
_SUMMARIZE_TRIGGER = 10  # fold once at least this many messages have aged past the keep window
```

Add after it:
```python
_MAX_ROUNDS = 6  # raised from 3 — browser automation needs navigate/fill/submit + final reply
```

- [ ] **Step 2: Update `_run_rounds` to use `_MAX_ROUNDS`**

In `backend/agent.py` around line 1026, change:
```python
async def _run_rounds(state: _ChatState) -> ChatResult:
    while state.rounds_done < 3:
```
to:
```python
async def _run_rounds(state: _ChatState) -> ChatResult:
    while state.rounds_done < _MAX_ROUNDS:
```

- [ ] **Step 3: Update the exhaustion test to match the new limit**

In `backend/tests/test_agent_chat.py`, find `test_chat_round_exhaustion_fails_clean` and change `range(3)` to `range(6)`:

```python
async def test_chat_round_exhaustion_fails_clean(fake_acompletion):
    # All 6 rounds keep returning tool calls so the loop never produces text.
    for i in range(6):
        fake_acompletion.responses.append(make_tool_call_response("list_reminders", {}, call_id=f"call_{i}"))

    result = await agent.chat("loop forever", session_id="test-session")

    assert result.reply == "I wasn't able to complete that — could you try rephrasing?"
    assert result.approval is None
    assert len(fake_acompletion.calls) == 6
```

- [ ] **Step 4: Add a test that verifies 4 consecutive tool rounds succeeds**

Append to `backend/tests/test_agent_chat.py`:

```python
async def test_chat_four_tool_rounds_succeeds(fake_acompletion):
    # Previously failed at round 3 with the "couldn't complete" message.
    for i in range(4):
        fake_acompletion.responses.append(
            make_tool_call_response("list_reminders", {}, call_id=f"call_{i}")
        )
    fake_acompletion.responses.append(make_text_response("All done, sir."))

    result = await agent.chat("do a lot", session_id="test-session")

    assert result.reply == "All done, sir."
    assert len(fake_acompletion.calls) == 5
```

- [ ] **Step 5: Run tests and verify both pass**

```
cd backend && pytest tests/test_agent_chat.py -v
```

Expected: all tests pass including `test_chat_round_exhaustion_fails_clean` and `test_chat_four_tool_rounds_succeeds`.

- [ ] **Step 6: Commit**

```
git add backend/agent.py backend/tests/test_agent_chat.py
git commit -m "fix: raise _run_rounds limit from 3 to 6 — browser automation needs navigate/fill/submit + final reply"
```

---

### Task 26.2 — Fix `ollama_model` default mismatch

**Files:**
- Modify: `backend/config.py` line 34

`.env.sample` documents `OLLAMA_MODEL=llama3.1:8b` (with tag) but `config.py` defaults to `"llama3.1"` (without tag). Without a `.env`, the wrong model name is used.

- [ ] **Step 1: Fix the default in `config.py`**

Find:
```python
    ollama_model: str = "llama3.1"
```
Change to:
```python
    ollama_model: str = "llama3.1:8b"
```

- [ ] **Step 2: Run tests**

```
cd backend && pytest -v
```

Expected: all tests pass (config default change doesn't break any test).

- [ ] **Step 3: Commit**

```
git add backend/config.py
git commit -m "fix: match ollama_model default to .env.sample (llama3.1:8b not llama3.1)"
```

---

### Task 26.3 — Remove dead `refresh_token_expire_days` config

**Files:**
- Modify: `backend/config.py` — remove field
- Modify: `.env.sample` — remove entry

`refresh_token_expire_days` has been in config since Phase 1a but there is no `/auth/refresh` endpoint and no frontend refresh logic. Tokens expire after 60 minutes with no way to renew. The 30-day entry in `.env.sample` actively misleads.

- [ ] **Step 1: Remove from `config.py`**

Find and delete:
```python
    refresh_token_expire_days: int = 30
```

- [ ] **Step 2: Check nothing reads it**

```
cd backend && grep -r "refresh_token_expire_days" .
```

Expected: zero matches (if matches found, remove those references too before continuing).

- [ ] **Step 3: Remove from `.env.sample`**

Find and delete from `.env.sample` (project root):
```
REFRESH_TOKEN_EXPIRE_DAYS=30
```

- [ ] **Step 4: Run tests**

```
cd backend && pytest -v
```

Expected: all tests pass.

- [ ] **Step 5: Commit**

```
git add backend/config.py .env.sample
git commit -m "chore: remove dead refresh_token_expire_days — no refresh endpoint exists"
```

---

### Task 26.4 — Move `pyinstaller` out of main requirements

**Files:**
- Modify: `backend/requirements.txt` — remove pyinstaller line
- Create: `backend/requirements-build.txt` — pyinstaller only

`pyinstaller` is annotated "build-time only, not needed to run the dev server" in `requirements.txt` but is still installed on `pip install -r requirements.txt`. It pulls in heavy native dependencies (~500 MB) irrelevant to running the backend.

- [ ] **Step 1: Create `backend/requirements-build.txt`**

```
# Phase 6 — Desktop packaging (build the Windows installer, not needed to run the dev server)
# Usage: pip install -r requirements-build.txt
pyinstaller>=6.21.0
```

- [ ] **Step 2: Remove pyinstaller from `requirements.txt`**

Find and delete these lines from `backend/requirements.txt`:
```
# Phase 6 — Desktop packaging (build-time only, not needed to run the dev server)
pyinstaller>=6.21.0
```

- [ ] **Step 3: Update the PyInstaller packaging note in `CLAUDE.md`**

Find the section in `CLAUDE.md` starting with:
```
- `backend/run_packaged.py` is the PyInstaller entrypoint ...
```

The packaging command line currently says `pyinstaller --onefile ...`. Add a note at the top of the bullet that the build deps are now in `requirements-build.txt`:

Change the bullet starting "Built via `pyinstaller --onefile`" to prepend:
```
Install build deps first: `pip install -r backend/requirements-build.txt`. Built via `pyinstaller --onefile ...`
```

(Preserve the rest of the bullet unchanged.)

- [ ] **Step 4: Run the backend to verify it still starts without pyinstaller installed**

This is a manual verification — confirm `uvicorn main:app --reload` still starts from `backend/` with the existing venv (pyinstaller is still installed in the existing venv, but the point is it's no longer a hard dependency for a fresh install).

- [ ] **Step 5: Commit**

```
git add backend/requirements.txt backend/requirements-build.txt CLAUDE.md
git commit -m "chore: split pyinstaller to requirements-build.txt — not needed to run dev server"
```

---

### Task 26.5 — Add `OLLAMA_VISION_MODEL` to `.env.sample`

**Files:**
- Modify: `.env.sample`

`config.py` has `ollama_vision_model: str = "llava"` and it's overridable via `OLLAMA_VISION_MODEL` env var, but `.env.sample` has no mention of it. Someone wanting a different vision model (e.g., `llava:13b`) has no hint they can set it.

- [ ] **Step 1: Add the entry to `.env.sample`**

Find the LLM section in `.env.sample`:
```
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=llama3.1:8b   # llama3.2:1b is faster but unreliable at tool calling; 8b is the practical minimum
```

Add after:
```
OLLAMA_VISION_MODEL=llava   # used by screenshot tool and image upload — pull with: ollama pull llava
```

- [ ] **Step 2: Commit**

```
git add .env.sample
git commit -m "docs: add OLLAMA_VISION_MODEL to .env.sample"
```

---

### Task 26.6 — Move wake word tuning constants to config

**Files:**
- Modify: `backend/config.py` — add 4 new settings
- Modify: `.env.sample` — add 4 new entries
- Modify: `backend/voice.py` — remove module-level `WAKEWORD_THRESHOLD`
- Modify: `backend/main.py` — read constants from settings

`CLAUDE.md` says these constants need "real-world tuning" but they're hardcoded. Surfacing them in `.env` lets the user adjust without editing source.

- [ ] **Step 1: Add 4 settings to `config.py`**

After `file_search_root` (the last existing setting), add:

```python
    # Voice wake word tuning (Phase 10) — CLAUDE.md flags these as needing real-world adjustment
    wakeword_threshold: float = 0.6
    silence_rms_threshold: int = 500
    silence_frames_to_stop: int = 15
    max_command_frames: int = 100
```

- [ ] **Step 2: Add entries to `.env.sample`**

Find the end of `.env.sample` (after `CALENDAR_PASSWORD=`) and add:

```
# ── Voice wake word tuning ────────────────────────────────────────────────────
# CLAUDE.md flags these as needing real-world adjustment after testing with a live mic.
# WAKEWORD_THRESHOLD=0.6        # score above which "hey jarvis" is considered detected (0–1)
# SILENCE_RMS_THRESHOLD=500     # int16 RMS energy below this counts as silence
# SILENCE_FRAMES_TO_STOP=15     # ~1.2s of silence (at 80ms/frame) ends a command
# MAX_COMMAND_FRAMES=100        # ~8s safety cap so a stuck command can't buffer forever
```

(Commented out — same convention as the ProtonMail entries that are also commented.)

- [ ] **Step 3: Remove `WAKEWORD_THRESHOLD` constant from `voice.py`**

In `backend/voice.py`, find:
```python
# Tuned against a "hey jarviss"-ish near-miss phrase scoring ~0.5 in testing,
# vs. ~0.99 for the real phrase — comfortably above the near-miss, below the hit.
WAKEWORD_THRESHOLD = 0.6
```

Remove the comment and constant line. (The value is now the default in `config.py`.)

- [ ] **Step 4: Update `main.py` to read constants from settings**

In `backend/main.py`, find the module-level constants:
```python
_SILENCE_RMS_THRESHOLD = 500  # int16 RMS energy below this counts as silence
_SILENCE_FRAMES_TO_STOP = 15  # ~1.2s of silence (at 80ms/frame) ends a command
_MAX_COMMAND_FRAMES = 100  # ~8s safety cap so a stuck command can't buffer forever
```

Remove all three lines.

Inside the `voice_listen` WebSocket handler, find the line:
```python
    await websocket.accept()
    state = "listening"
```

Add a `settings` read right before (or after `verify_token`):
```python
    await websocket.accept()
    settings = get_settings()
    state = "listening"
```

Then find the three usages and update:

`rms < _SILENCE_RMS_THRESHOLD` → `rms < settings.silence_rms_threshold`

`silence_frames >= _SILENCE_FRAMES_TO_STOP` → `silence_frames >= settings.silence_frames_to_stop`

`command_frames >= _MAX_COMMAND_FRAMES` → `command_frames >= settings.max_command_frames`

Find the wakeword threshold line:
```python
                if voice.predict_wakeword(samples) > voice.WAKEWORD_THRESHOLD:
```

Change to:
```python
                if voice.predict_wakeword(samples) > settings.wakeword_threshold:
```

- [ ] **Step 5: Run tests**

```
cd backend && pytest -v
```

Expected: all tests pass (no test covers the WebSocket handler's constants directly).

- [ ] **Step 6: Commit**

```
git add backend/config.py .env.sample backend/voice.py backend/main.py
git commit -m "feat: move wake word tuning constants to config/.env — real-world adjustment no longer requires editing source"
```

---

## Phase 27 — delete_task

One task. Follows the exact same pattern as `complete_task`.

---

### Task 27.1 — Add `delete_task` everywhere

**Files:**
- Modify: `backend/memory.py` — add `delete_task()`
- Modify: `backend/agent.py` — add dispatch in `_run_tool`, schema in `_TOOLS`, instruction in `_TOOL_INSTRUCTIONS`
- Modify: `backend/tests/test_agent_chat.py` — add agent-level integration test
- Modify: `backend/tests/test_memory.py` — add memory-level unit tests

Tasks can be `complete_task`'d but never removed. Completed tasks accumulate with no cleanup path.

- [ ] **Step 1: Write failing memory-level tests**

Open `backend/tests/test_memory.py`. Find the existing task tests (search for `test_complete_task` or similar). Add after the last task test:

```python
async def test_delete_task_removes_task(isolated_db):
    task_id = await memory.create_task("Delete me")
    deleted = await memory.delete_task(task_id)
    assert deleted is True
    tasks = await memory.list_tasks("all")
    assert not any(t["id"] == task_id for t in tasks)


async def test_delete_task_returns_false_for_missing_id(isolated_db):
    deleted = await memory.delete_task(99999)
    assert deleted is False
```

- [ ] **Step 2: Run to verify they fail**

```
cd backend && pytest tests/test_memory.py -k "delete_task" -v
```

Expected: both tests FAIL with `AttributeError: module 'memory' has no attribute 'delete_task'`.

- [ ] **Step 3: Implement `delete_task` in `memory.py`**

In `backend/memory.py`, find `complete_task`:
```python
async def complete_task(task_id: int) -> bool:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute(
            "UPDATE tasks SET status = 'done', completed_at = ? WHERE id = ? AND status = 'pending'",
            (datetime.now().isoformat(), task_id),
        )
        await db.commit()
        return cursor.rowcount > 0
```

Add immediately after it:
```python
async def delete_task(task_id: int) -> bool:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        await db.commit()
        return cursor.rowcount > 0
```

- [ ] **Step 4: Run memory tests to verify they pass**

```
cd backend && pytest tests/test_memory.py -k "delete_task" -v
```

Expected: both PASS.

- [ ] **Step 5: Write failing agent-level test**

In `backend/tests/test_agent_chat.py`, append:

```python
async def test_delete_task_inline_tool(fake_acompletion):
    task_id = await memory.create_task("to remove")
    fake_acompletion.responses.append(
        make_tool_call_response("delete_task", {"task_id": task_id}, call_id="call_1")
    )
    fake_acompletion.responses.append(make_text_response("Task deleted, sir."))

    result = await agent.chat("delete that task", session_id="test-session")

    assert result.reply == "Task deleted, sir."
    assert result.tools_used == ["delete_task"]
    tasks = await memory.list_tasks("all")
    assert not any(t["id"] == task_id for t in tasks)
```

- [ ] **Step 6: Run to verify it fails**

```
cd backend && pytest tests/test_agent_chat.py -k "delete_task" -v
```

Expected: FAIL — `delete_task` is an unknown tool, falls through to `f"Unknown tool: delete_task"`, model responds anyway but tasks aren't deleted.

- [ ] **Step 7: Add `delete_task` dispatch in `_run_tool`**

In `backend/agent.py`, find:
```python
        if name == "complete_task":
            done = await memory.complete_task(args["task_id"])
            return f"Task {args['task_id']} marked done." if done else f"No pending task with id {args['task_id']}."
```

Add immediately after:
```python
        if name == "delete_task":
            deleted = await memory.delete_task(args["task_id"])
            return f"Task {args['task_id']} deleted." if deleted else f"No task with id {args['task_id']}."
```

- [ ] **Step 8: Add schema to `_TOOLS`**

In `backend/agent.py`, find the `complete_task` schema block:
```python
    {
        "type": "function",
        "function": {
            "name": "complete_task",
            ...
        },
    },
```

Add immediately after it:
```python
    {
        "type": "function",
        "function": {
            "name": "delete_task",
            "description": "Permanently delete a task by its id (whether pending or done).",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "integer", "description": "The task id to delete"},
                },
                "required": ["task_id"],
            },
        },
    },
```

- [ ] **Step 9: Add instruction to `_TOOL_INSTRUCTIONS`**

Find the task instructions sentence in `_TOOL_INSTRUCTIONS`:
```python
    "Use create_task to add a to-do item with a title and optional description; list_tasks to "
    "see pending or completed tasks (pass status='all' to see everything); complete_task to "
    "mark one done by its id. "
```

Change to:
```python
    "Use create_task to add a to-do item with a title and optional description; list_tasks to "
    "see pending or completed tasks (pass status='all' to see everything); complete_task to "
    "mark one done by its id; delete_task to permanently remove a task by its id. "
```

- [ ] **Step 10: Run agent test to verify it passes**

```
cd backend && pytest tests/test_agent_chat.py -k "delete_task" -v
```

Expected: PASS.

- [ ] **Step 11: Run full test suite**

```
cd backend && pytest -v
```

Expected: all tests pass.

- [ ] **Step 12: Commit**

```
git add backend/memory.py backend/agent.py backend/tests/test_agent_chat.py backend/tests/test_memory.py
git commit -m "feat(phase-27): add delete_task — permanently remove a task by id"
```

---

## Phase 28 — Debounce `export_memory_md`

One task. `_build_system_prompt` writes `memory.md` to disk on every chat turn, including purely read-only exchanges. Since `memory.md` is a developer-readable window (not read back by the system), it only needs to update when facts or the rolling summary actually change.

---

### Task 28.1 — Remove `export_memory_md` from the hot path

**Files:**
- Modify: `backend/agent.py` — remove call from `_build_system_prompt`, add calls after mutations

- [ ] **Step 1: Remove the `export_memory_md` call from `_build_system_prompt`**

In `backend/agent.py`, find `_build_system_prompt`:
```python
async def _build_system_prompt(session_id: str, include_tools: bool = True) -> str:
    facts = await memory.get_facts()
    summary = await memory.get_summary(session_id)
    parts = [_BASE_SYSTEM_PROMPT]
    if include_tools:
        parts.append(_TOOL_INSTRUCTIONS)
    parts.append(f"Current date and time: {datetime.now().isoformat()}")
    if facts:
        parts.append("What you know about the user:\n" + "\n".join(f"- {k}: {v}" for k, v in facts.items()))
    if summary:
        parts.append("Summary of earlier conversation:\n" + summary)
    await memory.export_memory_md(session_id)
    return "\n\n".join(parts)
```

Remove the `await memory.export_memory_md(session_id)` line. The function becomes:
```python
async def _build_system_prompt(session_id: str, include_tools: bool = True) -> str:
    facts = await memory.get_facts()
    summary = await memory.get_summary(session_id)
    parts = [_BASE_SYSTEM_PROMPT]
    if include_tools:
        parts.append(_TOOL_INSTRUCTIONS)
    parts.append(f"Current date and time: {datetime.now().isoformat()}")
    if facts:
        parts.append("What you know about the user:\n" + "\n".join(f"- {k}: {v}" for k, v in facts.items()))
    if summary:
        parts.append("Summary of earlier conversation:\n" + summary)
    return "\n\n".join(parts)
```

- [ ] **Step 2: Call `export_memory_md` after `save_fact` and `forget_fact`**

In `_run_tool`, find:
```python
        if name == "save_fact":
            await memory.save_fact(args["key"], args["value"])
            return f"Saved: {args['key']} = {args['value']}"
        if name == "forget_fact":
            await memory.forget_fact(args["key"])
            return f"Forgotten: {args['key']}"
```

Change to:
```python
        if name == "save_fact":
            await memory.save_fact(args["key"], args["value"])
            await memory.export_memory_md("main")
            return f"Saved: {args['key']} = {args['value']}"
        if name == "forget_fact":
            await memory.forget_fact(args["key"])
            await memory.export_memory_md("main")
            return f"Forgotten: {args['key']}"
```

- [ ] **Step 3: Call `export_memory_md` after `save_summary` in `_maybe_summarize`**

Find `_maybe_summarize` and the line:
```python
    await memory.save_summary(session_id, new_summary, older[-1]["id"])
```

Change to:
```python
    await memory.save_summary(session_id, new_summary, older[-1]["id"])
    await memory.export_memory_md(session_id)
```

- [ ] **Step 4: Run full test suite**

```
cd backend && pytest -v
```

Expected: all tests pass. (`export_memory_md` is called in the path where facts change, which tests do trigger.)

- [ ] **Step 5: Commit**

```
git add backend/agent.py
git commit -m "perf(phase-28): only export memory.md when facts/summary change, not on every chat turn"
```

---

## Phase 29 — LLM Streaming

Four tasks. Adds a `/chat/stream` SSE endpoint that streams tokens to the frontend as the LLM generates them. Non-streaming `/chat` and `/chat/approve` are unchanged — approval resolution still uses the existing non-streaming path.

**Design overview:**
- Backend: new `stream_chat()` async generator in `agent.py` that calls LiteLLM with `stream=True`. Tool-call rounds accumulate streaming delta chunks and re-use `_run_tool`. The final text-only round streams tokens as they arrive.
- Backend: new `POST /chat/stream` endpoint in `main.py` that wraps `stream_chat()` in an `EventSourceResponse`.
- Frontend: new `streamMessage()` async generator in `lib/api.ts`. `page.tsx` appends an empty in-progress message and updates it token-by-token.

**SSE event shapes (JSON in the `data:` field):**
| Event | Fields |
|---|---|
| `token` | `{ type: "token", text: string }` |
| `tool` | `{ type: "tool", name: string }` |
| `approval` | `{ type: "approval", id: string, description: string }` |
| `done` | `{ type: "done", session_id: string, tools_used: string[] }` |
| `error` | `{ type: "error", message: string, session_id: string }` |

---

### Task 29.1 — Add `sse-starlette` dependency

**Files:**
- Modify: `backend/requirements.txt`

- [ ] **Step 1: Add dependency**

In `backend/requirements.txt`, find the Phase 17 block:
```
# Phase 17 — Browser-level tool (fetch + read a specific page)
requests>=2.32.0
beautifulsoup4>=4.12.0
```

Add after it:
```
# Phase 29 — LLM streaming (SSE endpoint)
sse-starlette>=1.6.5
```

- [ ] **Step 2: Install**

```
cd backend && .venv\Scripts\pip install sse-starlette>=1.6.5
```

Expected: installs successfully.

- [ ] **Step 3: Verify import works**

```
cd backend && .venv\Scripts\python -c "from sse_starlette.sse import EventSourceResponse; print('ok')"
```

Expected: prints `ok`.

- [ ] **Step 4: Commit**

```
git add backend/requirements.txt
git commit -m "deps(phase-29): add sse-starlette for streaming endpoint"
```

---

### Task 29.2 — Add `_stream_rounds` and `stream_chat` to `agent.py`

**Files:**
- Modify: `backend/agent.py` — add 2 dataclasses + 2 functions

- [ ] **Step 1: Add `_StreamedFunction` and `_StreamedToolCall` dataclasses**

In `backend/agent.py`, find the existing dataclasses block (the one with `_ChatState`, `ApprovalRequest`, etc., starting around line 688). Add before `_ChatState`:

```python
@dataclass
class _StreamedFunction:
    """Reconstructed tool-call function from a streaming delta accumulation."""
    name: str
    arguments: str


@dataclass
class _StreamedToolCall:
    """Drop-in replacement for LiteLLM's non-streaming tool call object, built
    from streaming deltas. Has the same .id and .function.name/.arguments
    interface that _run_tool, _append_tool_result, and resolve_approval expect."""
    id: str
    function: _StreamedFunction
```

- [ ] **Step 2: Add `_stream_rounds` async generator**

Add after `_run_rounds` (find `async def _run_rounds` and the function ends before `_IMAGE_MARKER`). Insert between `_run_rounds` and `_IMAGE_MARKER`:

```python
async def _stream_rounds(state: _ChatState):
    """Streaming variant of _run_rounds. Yields event dicts instead of a ChatResult.

    Tool-call rounds run non-streaming-style (accumulated from stream deltas internally)
    to keep _run_tool and _append_tool_result reusable. Only the final text-only round
    streams tokens as they arrive.
    """
    while state.rounds_done < _MAX_ROUNDS:
        state.rounds_done += 1

        streaming_resp = await litellm.acompletion(**state.kwargs, stream=True)

        accumulated: dict[int, _StreamedToolCall] = {}
        full_text = ""
        saw_tool_calls = False

        async for chunk in streaming_resp:
            delta = chunk.choices[0].delta

            if delta.tool_calls:
                saw_tool_calls = True
                for tc_delta in delta.tool_calls:
                    idx = tc_delta.index
                    if idx not in accumulated:
                        fn_name = ""
                        if tc_delta.function and tc_delta.function.name:
                            fn_name = tc_delta.function.name
                        accumulated[idx] = _StreamedToolCall(
                            id=tc_delta.id or "",
                            function=_StreamedFunction(name=fn_name, arguments=""),
                        )
                    entry = accumulated[idx]
                    if tc_delta.id:
                        entry.id = tc_delta.id
                    if tc_delta.function:
                        if tc_delta.function.name:
                            entry.function.name = tc_delta.function.name
                        if tc_delta.function.arguments:
                            entry.function.arguments += tc_delta.function.arguments

            elif delta.content:
                full_text += delta.content
                yield {"type": "token", "text": delta.content}

        if not saw_tool_calls:
            await memory.save_message(state.session_id, "assistant", full_text)
            yield {"type": "done", "session_id": state.session_id, "tools_used": state.tools_used}
            return

        tool_calls = [accumulated[i] for i in sorted(accumulated) if accumulated[i].function.name]

        # Append the assistant's tool-call message to history (dict form, same as LiteLLM history)
        state.kwargs["messages"].append({
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in tool_calls
            ],
        })

        for i, tc in enumerate(tool_calls):
            name = tc.function.name
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}

            if name in _APPROVAL_REQUIRED:
                approval_id = str(uuid.uuid4())
                _PENDING[approval_id] = _PendingApproval(
                    state=state,
                    tool_call=tc,
                    remaining=tool_calls[i + 1:],
                )
                yield {
                    "type": "approval",
                    "id": approval_id,
                    "description": _describe_action(name, args),
                }
                return

            result = await _run_tool(name, args)
            state.tools_used.append(name)
            _append_tool_result(state, tc, name, result)
            yield {"type": "tool", "name": name}

    msg = "I wasn't able to complete that — could you try rephrasing?"
    await memory.save_message(state.session_id, "assistant", msg)
    yield {"type": "error", "message": msg, "session_id": state.session_id}
```

- [ ] **Step 3: Add `stream_chat` entry point**

Add immediately after `_stream_rounds`, before `_IMAGE_MARKER`:

```python
async def stream_chat(message: str, session_id: str, image_b64: str | None = None):
    """Like chat() but yields SSE-style event dicts. See _stream_rounds for event shapes."""
    settings = get_settings()

    history = await memory.get_history(session_id)
    saved_text = message + _IMAGE_MARKER if image_b64 else message
    await memory.save_message(session_id, "user", saved_text)
    await _maybe_summarize(session_id, settings)
    system = await _build_system_prompt(session_id, include_tools=image_b64 is None)

    if image_b64:
        user_content = [
            {"type": "text", "text": message},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
        ]
    else:
        user_content = message

    messages = [{"role": "system", "content": system}, *history, {"role": "user", "content": user_content}]

    kwargs: dict = {
        "model": _resolve_model(settings, has_image=image_b64 is not None),
        "messages": messages,
    }
    if not image_b64:
        kwargs["tools"] = _TOOLS
        kwargs["tool_choice"] = "auto"
    if settings.llm_provider == "ollama":
        kwargs["api_base"] = settings.ollama_base_url

    state = _ChatState(session_id=session_id, kwargs=kwargs)
    async for event in _stream_rounds(state):
        yield event
```

- [ ] **Step 4: Verify the module imports cleanly**

```
cd backend && .venv\Scripts\python -c "import agent; print('ok')"
```

Expected: `ok` with no import errors.

- [ ] **Step 5: Commit**

```
git add backend/agent.py
git commit -m "feat(phase-29): add _stream_rounds and stream_chat generator to agent.py"
```

---

### Task 29.3 — Add `/chat/stream` SSE endpoint to `main.py`

**Files:**
- Modify: `backend/main.py`

- [ ] **Step 1: Add the import**

In `backend/main.py`, find the imports block. After:
```python
import agent
import memory
import voice
from agent import setup_llm
```

Add:
```python
from sse_starlette.sse import EventSourceResponse
```

Also add `json` to the stdlib imports at the top (it's likely already there; if not add it):
```python
import json
```

- [ ] **Step 2: Add the `/chat/stream` endpoint**

In `backend/main.py`, find the existing `/chat` endpoint (lines around `@app.post("/chat", response_model=ChatResponse)`). Add the new endpoint immediately after the `/chat/image` endpoint:

```python
@app.post("/chat/stream")
@limiter.limit("30/minute")
async def chat_stream(
    request: Request,
    body: ChatRequest,
    username: Annotated[str, Depends(get_current_user)],
):
    session_id = body.session_id or DEFAULT_SESSION_ID

    async def generate():
        try:
            async for event in agent.stream_chat(body.message, session_id):
                yield {"data": json.dumps(event)}
        except Exception as e:
            yield {"data": json.dumps({"type": "error", "message": str(e), "session_id": session_id})}

    return EventSourceResponse(generate())
```

- [ ] **Step 3: Smoke-test the endpoint manually**

Start the backend:
```
cd backend && .venv\Scripts\uvicorn main:app --reload
```

In a second terminal, log in and get a token, then:
```powershell
$token = (Invoke-RestMethod -Uri "http://localhost:8000/auth/login" -Method POST -ContentType "application/json" -Body '{"username":"admin","password":"changeme"}').access_token
Invoke-WebRequest -Uri "http://localhost:8000/chat/stream" -Method POST -ContentType "application/json" -Headers @{Authorization="Bearer $token"} -Body '{"message":"hello"}'
```

Expected: response body contains SSE-formatted lines like `data: {"type": "token", "text": "Good"}` ... `data: {"type": "done", ...}`.

- [ ] **Step 4: Commit**

```
git add backend/main.py
git commit -m "feat(phase-29): add /chat/stream SSE endpoint"
```

---

### Task 29.4 — Update frontend to consume SSE

**Files:**
- Modify: `frontend/lib/api.ts` — add `StreamEvent` type and `streamMessage()` generator
- Modify: `frontend/app/page.tsx` — replace `sendMessage()` call with streaming loop

- [ ] **Step 1: Add `StreamEvent` type and `streamMessage()` to `api.ts`**

Open `frontend/lib/api.ts`. Find the existing `ChatResponse` type and add below it:

```typescript
export type StreamEvent =
  | { type: "token"; text: string }
  | { type: "tool"; name: string }
  | { type: "approval"; id: string; description: string }
  | { type: "done"; session_id: string; tools_used: string[] }
  | { type: "error"; message: string; session_id: string };

export async function* streamMessage(
  message: string,
  sessionId: string,
  token: string,
): AsyncGenerator<StreamEvent> {
  const response = await fetch(`${apiBase()}/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ message, session_id: sessionId }),
  });

  if (!response.ok) {
    throw new Error(`HTTP ${response.status}`);
  }

  const reader = response.body!.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop()!;
      for (const line of lines) {
        if (line.startsWith("data: ")) {
          const raw = line.slice(6).trim();
          if (!raw || raw === "[DONE]") continue;
          try {
            yield JSON.parse(raw) as StreamEvent;
          } catch {
            // Malformed chunk — skip
          }
        }
      }
    }
  } finally {
    reader.releaseLock();
  }
}
```

- [ ] **Step 2: Update TypeScript imports in `page.tsx`**

In `frontend/app/page.tsx`, find the api import:
```typescript
import { apiBase, approveAction, ChatResponse, getDueReminders, sendMessage, sendMessageWithImage, synthesizeSpeech, transcribeAudio } from "@/lib/api";
```

Add `StreamEvent` and `streamMessage` to the import:
```typescript
import { apiBase, approveAction, ChatResponse, getDueReminders, sendMessage, sendMessageWithImage, streamMessage, StreamEvent, synthesizeSpeech, transcribeAudio } from "@/lib/api";
```

- [ ] **Step 3: Replace `sendMessage()` call with the streaming loop**

In `page.tsx`, find the existing `sendUserMessage` function (or wherever `sendMessage` is called for a text chat turn). It will look roughly like:

```typescript
  const handleSend = async () => {
    ...
    const resp = await sendMessage(text, sessionId, token);
    handleChatResponse(resp);
    ...
  };
```

Replace the `sendMessage` + `handleChatResponse` block with the streaming equivalent. The pattern is: add a placeholder in-progress message keyed by its `time` field, then update it token-by-token:

```typescript
  const handleSend = async () => {
    if (!input.trim() || loading) return;
    const text = input.trim();
    setInput("");
    setLoading(true);

    setMessages((prev) => [...prev, { role: "user", text, time: Date.now() }]);

    const msgTime = Date.now();
    // Add in-progress Jarvis message (empty, filled by streaming)
    setMessages((prev) => [...prev, { role: "jarvis", text: "", time: msgTime, tools: [] }]);

    try {
      const token = localStorage.getItem("token") ?? "";
      for await (const event of streamMessage(text, sessionId ?? "", token)) {
        if (event.type === "token") {
          setMessages((prev) =>
            prev.map((m) =>
              m.time === msgTime ? { ...m, text: m.text + event.text } : m
            )
          );
        } else if (event.type === "tool") {
          setMessages((prev) =>
            prev.map((m) =>
              m.time === msgTime
                ? { ...m, tools: [...(m.tools ?? []), event.name] }
                : m
            )
          );
        } else if (event.type === "done") {
          setMessages((prev) =>
            prev.map((m) =>
              m.time === msgTime
                ? { ...m, tools: event.tools_used.length ? event.tools_used : undefined }
                : m
            )
          );
          setSessionId(event.session_id);
        } else if (event.type === "approval") {
          // Remove in-progress placeholder — approval UI takes over
          setMessages((prev) => prev.filter((m) => m.time !== msgTime));
          setPendingApproval({ id: event.id, description: event.description });
        } else if (event.type === "error") {
          setMessages((prev) =>
            prev.map((m) =>
              m.time === msgTime ? { ...m, text: event.message } : m
            )
          );
        }
      }
    } catch (err) {
      setMessages((prev) =>
        prev.map((m) =>
          m.time === msgTime ? { ...m, text: "Connection error." } : m
        )
      );
    } finally {
      setLoading(false);
    }
  };
```

**Note:** The exact variable names in the existing `page.tsx` (`input`, `sessionId`, `setSessionId`, `setPendingApproval`, `token`) will match whatever the file currently uses. Read the file first and adjust accordingly. Do not rename existing variables — match the existing style.

- [ ] **Step 4: Run TypeScript type-check**

```
cd frontend && npx tsc --noEmit
```

Expected: zero type errors.

- [ ] **Step 5: Start dev server and manually test**

```
cd frontend && npm run dev
```

Open `http://localhost:3000`. Send a message. Expected: text appears token-by-token as it's generated rather than all at once after a delay.

Also test: ask Jarvis to do a web search (non-approval tool). Expected: tool badge appears, then tokens stream in.

Also test: ask Jarvis to run a shell command (approval-gated tool). Expected: approval prompt appears normally, approve, response appears (non-streaming since approval flow uses `/chat/approve`).

- [ ] **Step 6: Commit**

```
git add frontend/lib/api.ts frontend/app/page.tsx
git commit -m "feat(phase-29): stream chat responses token-by-token via SSE"
```

---

## Self-Review

**Spec coverage:**

| Improvement | Task |
|---|---|
| `_run_rounds` limit bug | 26.1 |
| `ollama_model` default mismatch | 26.2 |
| Dead `refresh_token_expire_days` config | 26.3 |
| `pyinstaller` in main requirements | 26.4 |
| `OLLAMA_VISION_MODEL` missing from `.env.sample` | 26.5 |
| Wake word constants not in config | 26.6 |
| `delete_task` missing | 27.1 |
| `export_memory_md` on every chat turn | 28.1 |
| LLM streaming | 29.1–29.4 |

All 9 improvements covered. No placeholders. Types in `api.ts` (`StreamEvent`) are defined before they're used in `page.tsx`. The `_StreamedToolCall`/`_StreamedFunction` dataclasses are defined before `_stream_rounds` uses them. The `_MAX_ROUNDS` constant introduced in 26.1 is already present when `_stream_rounds` references it in 29.2.
