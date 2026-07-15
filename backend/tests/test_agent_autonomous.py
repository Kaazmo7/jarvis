import asyncio

import agent
import memory
import tools
from tests.conftest import make_text_response, make_tool_call_response


async def test_run_task_requires_approval(fake_acompletion):
    fake_acompletion.responses.append(
        make_tool_call_response("run_task", {"goal": "research AI news and save a note"}, call_id="call_1")
    )
    result = await agent.chat("research AI news and save a note", session_id="test-session")
    assert result.approval is not None
    assert "research AI news" in result.approval.description
    assert await memory.get_due_task_results() == []  # nothing started yet


async def test_autonomous_task_runs_tools_and_stores_report(fake_acompletion, monkeypatch):
    called = []

    async def fake_search(query):
        called.append(query)
        return "Top headline: AI does things."

    monkeypatch.setitem(tools.TOOLS, "web_search", fake_search)
    fake_acompletion.responses.append(
        make_tool_call_response("web_search", {"query": "AI news"}, call_id="call_1")
    )
    fake_acompletion.responses.append(make_text_response("Done: found the headline, sir."))

    await agent._run_autonomous_task("find AI news")

    assert called == ["AI news"]
    due = await memory.get_due_task_results()
    assert len(due) == 1
    assert due[0]["goal"] == "find AI news"
    assert due[0]["content"] == "Done: found the headline, sir."
    assert due[0]["status"] == "success"
    # Marks delivered on read — a second poll returns nothing.
    assert await memory.get_due_task_results() == []


async def test_autonomous_task_refuses_gated_tools(fake_acompletion, monkeypatch):
    executed = []

    async def recording_run_tool(name, args):
        executed.append(name)
        return "ran"

    monkeypatch.setattr(agent, "_run_tool", recording_run_tool)
    fake_acompletion.responses.append(
        make_tool_call_response("run_shell", {"command": "echo pwned"}, call_id="call_1")
    )
    fake_acompletion.responses.append(make_text_response("Could not run that, sir."))

    await agent._run_autonomous_task("do something risky")

    assert executed == []  # gated call never reached _run_tool
    refusal_msgs = [
        m for m in fake_acompletion.calls[1]["messages"]
        if isinstance(m, dict) and m.get("role") == "tool"
    ]
    assert "not available in autonomous background tasks" in refusal_msgs[-1]["content"]
    due = await memory.get_due_task_results()
    assert due[0]["content"] == "Could not run that, sir."


async def test_autonomous_task_gated_tools_not_offered(fake_acompletion):
    fake_acompletion.responses.append(make_text_response("Nothing to do, sir."))
    await agent._run_autonomous_task("trivial goal")
    offered = {t["function"]["name"] for t in fake_acompletion.calls[0]["tools"]}
    assert not (offered & agent._APPROVAL_REQUIRED)
    assert "generate_image" not in offered  # base64 would flood the task context


async def test_autonomous_task_timeout_stores_result(monkeypatch, isolated_db):
    import litellm

    async def hanging(**kwargs):
        await asyncio.sleep(30)

    monkeypatch.setattr(litellm, "acompletion", hanging)
    monkeypatch.setattr(isolated_db, "task_timeout_seconds", 0)

    await agent._run_autonomous_task("slow goal")

    due = await memory.get_due_task_results()
    assert len(due) == 1
    assert "time limit" in due[0]["content"]
    assert due[0]["status"] == "warning"
    assert (await memory.list_activity_items())[0]["severity"] == "warning"


async def test_autonomous_task_failure_records_error_activity(monkeypatch):
    async def fail(*args, **kwargs):
        raise RuntimeError("reactor offline")

    monkeypatch.setattr(agent, "_autonomous_task_loop", fail)
    await agent._run_autonomous_task("repair reactor")

    due = await memory.get_due_task_results()
    assert due[0]["status"] == "error"
    assert "reactor offline" in due[0]["content"]
    item = (await memory.list_activity_items())[0]
    assert item["severity"] == "error"
    assert "repair reactor" in item["title"]
