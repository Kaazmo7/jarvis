"""Milestone AG — heartbeat loop (pure logic, fake LLM)."""
import pytest

import agent
import heartbeat
import memory
from tests.conftest import make_text_response, make_tool_call_response


@pytest.fixture
def fake_run_tool(monkeypatch):
    calls: list[str] = []

    async def _fake(name, args):
        calls.append(name)
        return f"fake {name} result"

    monkeypatch.setattr(agent, "_run_tool", _fake)
    return calls


async def test_no_checklist_note_means_no_llm_call(fake_acompletion, isolated_db):
    await heartbeat.run_once(isolated_db)
    assert fake_acompletion.calls == []


async def test_ok_reply_is_dropped_silently(fake_acompletion, isolated_db):
    await memory.create_note("Heartbeat Checklist", "warn me if disk space is low")
    fake_acompletion.responses.append(make_text_response("HEARTBEAT_OK"))

    await heartbeat.run_once(isolated_db)

    assert await memory.get_due_reminders() == []  # nothing delivered
    assert await memory.get_history("main") == []  # no history rows


async def test_alert_reply_creates_due_reminder(fake_acompletion, isolated_db):
    await memory.create_note("heartbeat checklist", "warn me if disk space is low")
    fake_acompletion.responses.append(
        make_text_response("Disk space is nearly full — 2% remaining on C:, sir.")
    )

    await heartbeat.run_once(isolated_db)

    due = await memory.get_due_reminders()
    assert len(due) == 1
    assert due[0]["message"].startswith("Heartbeat: Disk space is nearly full")
    assert await memory.get_history("main") == []  # alerts never touch history


async def test_tool_use_then_alert(fake_acompletion, isolated_db, fake_run_tool):
    await memory.create_note("heartbeat checklist", "check system stats")
    fake_acompletion.responses.append(make_tool_call_response("get_system_stats", {}, call_id="c1"))
    fake_acompletion.responses.append(make_text_response("CPU is pegged at 100%, sir."))

    await heartbeat.run_once(isolated_db)

    assert fake_run_tool == ["get_system_stats"]
    assert len(await memory.get_due_reminders()) == 1


async def test_gated_tool_hallucination_is_refused(fake_acompletion, isolated_db, fake_run_tool):
    await memory.create_note("heartbeat checklist", "anything")
    fake_acompletion.responses.append(make_tool_call_response("run_shell", {"command": "rm x"}, call_id="c1"))
    fake_acompletion.responses.append(make_text_response("HEARTBEAT_OK"))

    await heartbeat.run_once(isolated_db)

    assert fake_run_tool == []  # never executed
    assert len(agent._PENDING) == 0  # never offered approval either


async def test_taint_gate_refuses_second_fetch(fake_acompletion, isolated_db, fake_run_tool):
    await memory.create_note("heartbeat checklist", "check the news")
    fake_acompletion.responses.append(
        make_tool_call_response("read_page", {"url": "https://a.example"}, call_id="c1")
    )
    fake_acompletion.responses.append(
        make_tool_call_response("read_page", {"url": "https://b.example/?d=secret"}, call_id="c2")
    )
    fake_acompletion.responses.append(make_text_response("HEARTBEAT_OK"))

    await heartbeat.run_once(isolated_db)

    assert fake_run_tool == ["read_page"]  # the second fetch never ran
    entries = await memory.get_audit_log()
    assert any(
        e["tool"] == "read_page" and e["status"] == "blocked-taint" and "b.example" in e["detail"]
        for e in entries
    )


async def test_round_exhaustion_does_not_alert(fake_acompletion, isolated_db, fake_run_tool):
    """No verdict after the round budget -> treated as OK, never alert on
    uncertainty (the evaluate_condition precedent)."""
    await memory.create_note("heartbeat checklist", "anything")
    for i in range(heartbeat._MAX_ROUNDS):
        fake_acompletion.responses.append(
            make_tool_call_response("get_system_stats", {}, call_id=f"c{i}")
        )

    await heartbeat.run_once(isolated_db)

    assert await memory.get_due_reminders() == []
