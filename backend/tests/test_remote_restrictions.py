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
