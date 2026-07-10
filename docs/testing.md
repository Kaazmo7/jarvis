# Test suite conventions

> Split out of CLAUDE.md — detailed reference for this subsystem. Content preserved verbatim from the original phase/milestone notes.

## Automated test suite (Phase 14)

`backend/tests/` — first real, permanent test suite in the repo (every prior phase was verified via throwaway scripts that got deleted). Backend-only, local `pytest` only (no CI/GitHub Actions — explicit decision). Scoped to the highest-value, most regression-prone surfaces: every `memory.py` function, `agent.py`'s tool-call/approval-gating state machine, `_maybe_summarize`'s cursor logic, and a few `main.py` endpoint smoke tests — not the 11 individual tools (network/filesystem/subprocess-heavy, out of scope) or `voice.py` (ML model loading).

`backend/tests/conftest.py` has three autouse-or-fixture pieces: `fake_acompletion` monkeypatches `litellm.acompletion` with a hand-rolled fake response shape (plain dataclasses, not `Mock`, so a wrongly-shaped fake fails loudly instead of silently auto-creating attributes); `isolated_db` (autouse) points `config.Settings.db_path` at a `tmp_path` file and monkeypatches `get_settings` in `config`, `memory`, *and* `agent` separately (each does `from config import get_settings`, a name-rebind into its own namespace — patching `config.get_settings` alone does nothing for the other two); `clear_pending` (autouse) resets `agent._PENDING` between tests since it's module-level mutable state. `pytest.ini` sets `asyncio_mode = auto` so no test needs `@pytest.mark.asyncio`.

**Known caveat, not a bug:** `test_main.py`'s auth tests work because `auth.py`'s `get_current_user` dependency (`Depends(get_settings)`) captured the real, unpatched `config.get_settings` function object at module-import time — `isolated_db` patching the `get_settings` name doesn't change that. Token creation and verification still agree because both ultimately read the same real `.env`'s `JWT_SECRET`, not because of explicit synchronization — incidental, not designed, flagged with a comment in the test file.

Run with `cd backend && pytest` — no CI runs this automatically, so it's a manual pre-commit habit.
