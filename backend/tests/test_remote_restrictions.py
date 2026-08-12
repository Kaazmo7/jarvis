from starlette.datastructures import Headers

import agent
import memory
from ratelimit import came_via_tunnel
from tests.conftest import make_text_response, make_tool_call_response


def test_came_via_tunnel_detects_header():
    assert came_via_tunnel(Headers({"CF-Connecting-IP": "1.2.3.4"})) is True
    assert came_via_tunnel(Headers({"cf-connecting-ip": "1.2.3.4"})) is True  # case-insensitive
    assert came_via_tunnel(Headers({"host": "jarvis.m4tthew.org"})) is False


async def test_remote_run_shell_is_blocked(fake_acompletion):
    # Round 1: the model asks to run a shell command from a remote origin.
    fake_acompletion.responses.append(
        make_tool_call_response("run_shell", {"command": "echo hi"}, call_id="call_1")
    )
    # Round 2: after the block is folded back, the model produces a final reply.
    fake_acompletion.responses.append(make_text_response("I can't run that remotely, sir."))

    result = await agent.chat("run echo hi", session_id="s", remote=True, origin="remote")

    # Refused without running or offering approval.
    assert result.approval is None
    assert "run_shell" not in result.tools_used
    assert len(agent._PENDING) == 0
    assert result.reply == "I can't run that remotely, sir."

    entries = await memory.get_audit_log()
    assert any(e["tool"] == "run_shell" and e["status"] == "blocked-remote" for e in entries)


async def test_remote_browser_navigation_is_blocked(fake_acompletion):
    """A remote token holder can approve their own prompts, so browser tools
    must not offer a route into localhost/private pages."""
    fake_acompletion.responses.append(
        make_tool_call_response("browser_navigate", {"url": "http://127.0.0.1:8000/health"})
    )
    fake_acompletion.responses.append(make_text_response("I can't browse locally from remote."))

    result = await agent.chat("open the local dashboard", session_id="s", remote=True, origin="remote")

    assert result.approval is None
    assert "browser_navigate" not in result.tools_used
    assert len(agent._PENDING) == 0
    entries = await memory.get_audit_log()
    assert any(e["tool"] == "browser_navigate" and e["status"] == "blocked-remote" for e in entries)


async def test_local_run_shell_still_prompts_for_approval(fake_acompletion):
    fake_acompletion.responses.append(
        make_tool_call_response("run_shell", {"command": "echo hi"}, call_id="call_1")
    )
    result = await agent.chat("run echo hi", session_id="s", remote=False, origin="local")

    assert result.approval is not None  # local path unchanged — pauses for approval
    assert len(agent._PENDING) == 1


async def test_remote_block_disabled_by_setting(fake_acompletion, isolated_db):
    isolated_db.remote_tool_restrictions = False
    fake_acompletion.responses.append(
        make_tool_call_response("run_shell", {"command": "echo hi"}, call_id="call_1")
    )
    result = await agent.chat("run echo hi", session_id="s", remote=True, origin="remote")

    # With the toggle off, even a remote request reaches the normal approval path.
    assert result.approval is not None
    assert len(agent._PENDING) == 1


# Milestone L — the block also covers read/exfiltration tools (read_file etc.),
# which are ungated locally.

async def test_remote_read_file_is_blocked(fake_acompletion, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("top secret")
    fake_acompletion.responses.append(
        make_tool_call_response("read_file", {"path": str(secret)}, call_id="call_1")
    )
    fake_acompletion.responses.append(make_text_response("I can't read files remotely, sir."))

    result = await agent.chat("read that file", session_id="s", remote=True, origin="remote")

    assert result.approval is None
    assert "read_file" not in result.tools_used
    assert len(agent._PENDING) == 0

    entries = await memory.get_audit_log()
    blocked = [e for e in entries if e["tool"] == "read_file" and e["status"] == "blocked-remote"]
    assert blocked
    # Ungated tools log name-only detail (_audit_detail) — the raw path never lands in the log.
    assert blocked[0]["detail"] == ""


async def test_local_read_file_runs_ungated(fake_acompletion, tmp_path):
    f = tmp_path / "note.txt"
    f.write_text("hello from disk")
    fake_acompletion.responses.append(
        make_tool_call_response("read_file", {"path": str(f)}, call_id="call_1")
    )
    fake_acompletion.responses.append(make_text_response("It says hello from disk."))

    result = await agent.chat("read that file", session_id="s", remote=False, origin="local")

    # Local path unchanged — read_file is ungated and just runs.
    assert result.approval is None
    assert "read_file" in result.tools_used


async def test_remote_read_allowed_when_restrictions_disabled(fake_acompletion, isolated_db, tmp_path):
    isolated_db.remote_tool_restrictions = False
    f = tmp_path / "note.txt"
    f.write_text("hello from disk")
    fake_acompletion.responses.append(
        make_tool_call_response("read_file", {"path": str(f)}, call_id="call_1")
    )
    fake_acompletion.responses.append(make_text_response("It says hello from disk."))

    result = await agent.chat("read that file", session_id="s", remote=True, origin="remote")

    assert result.approval is None
    assert "read_file" in result.tools_used


# Milestone R — run_task is blocked remotely. Its autonomous loop offers ungated
# read/exfiltration tools with no remote context, so a remote token-holder
# approving a run_task would bypass the J/L remote blocks. Refuse launch instead.


async def test_remote_run_task_is_blocked(fake_acompletion, monkeypatch):
    launched = False

    async def fake_launch(goal):
        nonlocal launched
        launched = True

    monkeypatch.setattr(agent, "_run_autonomous_task", fake_launch)
    fake_acompletion.responses.append(
        make_tool_call_response("run_task", {"goal": "read my files and summarize"}, call_id="call_1")
    )
    fake_acompletion.responses.append(make_text_response("I can't run background tasks remotely, sir."))

    result = await agent.chat("research my files", session_id="s", remote=True, origin="remote")

    # Refused without launching the background task or offering approval.
    assert launched is False
    assert result.approval is None
    assert "run_task" not in result.tools_used
    assert len(agent._PENDING) == 0

    entries = await memory.get_audit_log()
    assert any(e["tool"] == "run_task" and e["status"] == "blocked-remote" for e in entries)


async def test_local_run_task_still_prompts_for_approval(fake_acompletion):
    fake_acompletion.responses.append(
        make_tool_call_response("run_task", {"goal": "research X and save a note"}, call_id="call_1")
    )
    result = await agent.chat("do a multi-step task", session_id="s", remote=False, origin="local")

    # Local path unchanged — run_task is approval-gated and pauses for approval.
    assert result.approval is not None
    assert len(agent._PENDING) == 1
