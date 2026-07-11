"""Milestone AF — sleep-time memory consolidation (pure logic, fake LLM)."""
import json
import time

import pytest

import agent
import memory
import sleep_memory
from tests.conftest import make_text_response


@pytest.fixture(autouse=True)
def reset_fingerprints():
    """The no-repay fingerprints are module-global — isolate them per test."""
    sleep_memory._facts_fingerprint = None
    sleep_memory._summary_fingerprint = None
    yield
    sleep_memory._facts_fingerprint = None
    sleep_memory._summary_fingerprint = None


async def test_consolidation_merges_duplicates_and_audits(fake_acompletion, isolated_db):
    await memory.save_fact("favorite color", "blue")
    await memory.save_fact("fav color", "blue")
    await memory.save_fact("dog name", "Rex")
    revised = {
        "facts": {"favorite color": "blue", "dog name": "Rex"},
        "changes": ["merged 'fav color' into 'favorite color'"],
    }
    fake_acompletion.responses.append(make_text_response(json.dumps(revised)))

    await sleep_memory.consolidate_facts(isolated_db)

    assert await memory.get_facts() == {"favorite color": "blue", "dog name": "Rex"}
    entries = await memory.get_audit_log()
    assert any(
        e["tool"] == "memory_consolidation" and "merged" in e["detail"] for e in entries
    )


async def test_consolidation_rejects_suspicious_shrink(fake_acompletion, isolated_db):
    for i in range(4):
        await memory.save_fact(f"fact {i}", str(i))
    fake_acompletion.responses.append(
        make_text_response('{"facts": {"fact 0": "0"}, "changes": ["nuked the rest"]}')
    )

    await sleep_memory.consolidate_facts(isolated_db)

    assert len(await memory.get_facts()) == 4  # rejected, nothing deleted


async def test_consolidation_never_repays_unchanged_facts(fake_acompletion, isolated_db):
    await memory.save_fact("a", "1")
    await memory.save_fact("b", "2")
    fake_acompletion.responses.append(
        make_text_response('{"facts": {"a": "1", "b": "2"}, "changes": []}')
    )

    await sleep_memory.consolidate_facts(isolated_db)  # attempt fingerprinted
    await sleep_memory.consolidate_facts(isolated_db)  # must not call the LLM again

    assert len(fake_acompletion.calls) == 1


async def test_summary_rewrite_preserves_cursor(fake_acompletion, isolated_db):
    rambling = "The user likes blue. The user mentioned liking blue again. " * 10
    await memory.save_summary("main", rambling, 7)
    fake_acompletion.responses.append(make_text_response("The user likes blue."))

    await sleep_memory.rewrite_summary(isolated_db)

    assert await memory.get_summary("main") == "The user likes blue."
    assert await memory.get_summary_cursor("main") == 7  # rewrite never moves the cursor
    entries = await memory.get_audit_log()
    assert any(e["tool"] == "summary_rewrite" for e in entries)


async def test_short_summary_is_not_rewritten(fake_acompletion, isolated_db):
    await memory.save_summary("main", "brief and fine", 3)

    await sleep_memory.rewrite_summary(isolated_db)

    assert fake_acompletion.calls == []
    assert await memory.get_summary("main") == "brief and fine"


async def test_extraction_saves_new_facts_and_advances_cursor(fake_acompletion, isolated_db):
    await memory.save_fact("name", "Matthew")
    for role, text in [
        ("user", "by the way, my sister Anna is visiting on Friday"),
        ("assistant", "Noted, sir."),
        ("user", "set a reminder for that"),
        ("assistant", "Done, sir."),
    ]:
        await memory.save_message("main", role, text)
    fake_acompletion.responses.append(
        make_text_response('{"sister name": "Anna", "name": "must not overwrite"}')
    )

    await sleep_memory.extract_facts(isolated_db)

    facts = await memory.get_facts()
    assert facts["sister name"] == "Anna"
    assert facts["name"] == "Matthew"  # existing keys never overwritten
    assert await memory.get_sleep_cursor(sleep_memory._EXTRACTION_CURSOR_KEY) > 0

    # No new messages since the cursor -> the same conversation is never re-mined.
    await sleep_memory.extract_facts(isolated_db)
    assert len(fake_acompletion.calls) == 1


async def test_no_pass_runs_while_active(fake_acompletion, isolated_db):
    agent.touch_activity()  # a chat turn just happened
    await memory.save_fact("favorite color", "blue")
    await memory.save_fact("fav color", "blue")

    await sleep_memory.run_pass(isolated_db)

    assert fake_acompletion.calls == []


async def test_pass_runs_when_idle(fake_acompletion, isolated_db, monkeypatch):
    monkeypatch.setattr(agent, "_LAST_ACTIVITY", time.monotonic() - 3600)
    await memory.save_fact("favorite color", "blue")
    await memory.save_fact("fav color", "blue")
    fake_acompletion.responses.append(
        make_text_response('{"facts": {"favorite color": "blue"}, "changes": ["merged"]}')
    )

    await sleep_memory.run_pass(isolated_db)

    assert await memory.get_facts() == {"favorite color": "blue"}
