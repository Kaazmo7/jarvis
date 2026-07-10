# Test suite conventions

> Split out of CLAUDE.md — detailed reference for this subsystem. Content preserved verbatim from the original phase/milestone notes.

## Automated test suite (Phase 14)

`backend/tests/` — first real, permanent test suite in the repo (every prior phase was verified via throwaway scripts that got deleted). Backend-only, local `pytest` only (no CI/GitHub Actions — explicit decision). Scoped to the highest-value, most regression-prone surfaces: every `memory.py` function, `agent.py`'s tool-call/approval-gating state machine, `_maybe_summarize`'s cursor logic, and a few `main.py` endpoint smoke tests — not the 11 individual tools (network/filesystem/subprocess-heavy, out of scope) or `voice.py` (ML model loading).

`backend/tests/conftest.py` has three autouse-or-fixture pieces: `fake_acompletion` monkeypatches `litellm.acompletion` with a hand-rolled fake response shape (plain dataclasses, not `Mock`, so a wrongly-shaped fake fails loudly instead of silently auto-creating attributes); `isolated_db` (autouse) points `config.Settings.db_path` at a `tmp_path` file and monkeypatches `get_settings` in `config`, `memory`, *and* `agent` separately (each does `from config import get_settings`, a name-rebind into its own namespace — patching `config.get_settings` alone does nothing for the other two); `clear_pending` (autouse) resets `agent._PENDING` between tests since it's module-level mutable state. `pytest.ini` sets `asyncio_mode = auto` so no test needs `@pytest.mark.asyncio`.

**Known caveat, not a bug:** `test_main.py`'s auth tests work because `auth.py`'s `get_current_user` dependency (`Depends(get_settings)`) captured the real, unpatched `config.get_settings` function object at module-import time — `isolated_db` patching the `get_settings` name doesn't change that. Token creation and verification still agree because both ultimately read the same real `.env`'s `JWT_SECRET`, not because of explicit synchronization — incidental, not designed, flagged with a comment in the test file.

Run with `cd backend && pytest` — no CI runs this automatically, so it's a manual pre-commit habit.

## Tool-gating invariant tests (VISION.md Milestone T)

`tests/test_tool_gating.py` closes the coverage gap the Milestone R bug exposed: per-tool gating enforcement was verified only by reading code, so a tool silently dropping out of a gating set (or a choke point being bypassed) wasn't caught by any test. It pins the security invariants of Milestones J/L/M/R — pure logic, fake LLM, no network — and is deliberately **parametrized over the live sets** (`agent._REMOTE_BLOCKED`, `agent._APPROVAL_REQUIRED`) so it stays correct as the registry grows: every remote-blocked tool is refused on a remote turn (no `_PENDING`, `blocked-remote` audit entry); every approval-required tool pauses on a local turn.

**The one thing parametrization can't catch — and the fix:** a test that iterates `_REMOTE_BLOCKED` cannot notice a tool being *removed* from it (the loop just stops generating that case). So `_MUST_BLOCK_REMOTE` is an explicit by-name floor set (the 12 host-mutation/surveillance/exfiltration/delegation tools) asserted as a subset — removal fails loudly, new additions are fine. And `test_autonomous_loop_is_unrestricted_so_run_task_must_be_remote_blocked` pins the *reasoning* behind R as two coupled facts: the sub-agent loop deliberately offers ungated remote-blocked tools (so a local "research my files" task works), therefore its only entry point (`run_task`) must be remote-blocked. **Verified these bite**: temporarily reverting R's `remote_blocked=True` fails exactly the floor pin and the autonomous-loop guard, nothing else. Full suite: **183 passed** (32 new: 12 remote-blocked × refused, 18 approval-required × pause, plus the floor pin and the loop guard).

This is a deliberate, contained widening of Phase 14's "tools are out of scope" rule: still no tests of the tools' network/subprocess *implementations* — only the gating decisions around them, which are pure logic and are the security-load-bearing part.
