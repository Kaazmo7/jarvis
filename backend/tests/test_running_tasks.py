"""Milestone AN — durable background tasks (restart-visible run_task).

launch_task records an in-flight run in running_tasks before scheduling it and
the wrapper clears the row once the result is durably written, so a backend
restart mid-run leaves a leftover row that the startup sweep converts into an
"interrupted" task_result instead of losing the run silently. No auto-relaunch,
no checkpointing — crash visibility only.
"""
import asyncio

import agent
import main
import memory
from tests.conftest import make_text_response


async def test_launch_task_inserts_running_row(isolated_db, monkeypatch):
    # Freeze the wrapper so the row it would clear survives to be inspected.
    async def never_finish(goal, running_id=None):
        await asyncio.Event().wait()

    monkeypatch.setattr(agent, "_run_autonomous_task", never_finish)
    published = []

    async def capture(event):
        published.append(event)

    monkeypatch.setattr(agent.events, "publish", capture)
    await agent.launch_task("research arc reactors", origin="chat")

    rows = await memory.get_running_tasks()
    assert len(rows) == 1
    assert rows[0]["goal"] == "research arc reactors"
    assert rows[0]["origin"] == "chat"
    assert published == [{"type": "task_started", "task": rows[0]}]


async def test_schedule_launched_row_carries_origin_schedule(isolated_db, monkeypatch):
    async def never_finish(goal, running_id=None):
        await asyncio.Event().wait()

    monkeypatch.setattr(agent, "_run_autonomous_task", never_finish)
    await agent.launch_task("summarize my week", origin="schedule")

    rows = await memory.get_running_tasks()
    assert rows[0]["origin"] == "schedule"


async def test_completed_task_clears_running_row_and_leaves_no_residue(
    fake_acompletion, isolated_db
):
    fake_acompletion.responses.append(make_text_response("Done, sir."))

    await agent.launch_task("find AI news", origin="chat")
    # Let the fire-and-forget wrapper run to completion.
    await asyncio.gather(*list(agent._BACKGROUND_TASKS))

    assert await memory.get_running_tasks() == []  # cleared on completion
    due = await memory.get_due_task_results()
    assert len(due) == 1
    assert due[0]["content"] == "Done, sir."


async def test_run_autonomous_task_deletes_row_after_result(fake_acompletion, isolated_db):
    running_id = await memory.create_running_task("slow goal", "chat")
    fake_acompletion.responses.append(make_text_response("Finished the report."))

    await agent._run_autonomous_task("slow goal", running_id)

    assert await memory.get_running_tasks() == []
    due = await memory.get_due_task_results()
    assert due[0]["content"] == "Finished the report."


async def test_startup_sweep_reports_orphan_as_interrupted(isolated_db):
    # A row left behind because the process died mid-run.
    await memory.create_running_task("build the suit", "chat")

    await main._sweep_interrupted_tasks()

    assert await memory.get_running_tasks() == []  # swept clean
    due = await memory.get_due_task_results()
    assert len(due) == 1
    assert due[0]["goal"] == "build the suit"
    assert "interrupted" in due[0]["content"]
    assert due[0]["status"] == "warning"
    assert (await memory.list_activity_items())[0]["severity"] == "warning"


async def test_startup_sweep_noop_without_orphans(isolated_db):
    await main._sweep_interrupted_tasks()
    assert await memory.get_due_task_results() == []
