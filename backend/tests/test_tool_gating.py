"""Milestone T — security-invariant tests over the tool-gating paths.

These pin the enforcement that Milestones J/L/M/R rely on, so a regression
(a tool dropping out of a gating set, or a choke point being bypassed) fails
a test instead of only being catchable by reading code — which is exactly how
R's run_task bypass slipped through. Pure logic: fake LLM, no network.
"""
import pytest

import agent
import memory
from tests.conftest import make_text_response, make_tool_call_response

# The floor of tools that must ALWAYS be remote-blocked. Pinned by explicit
# name because a test parametrized over agent._REMOTE_BLOCKED alone cannot catch
# a tool being *removed* from the set — the parametrization would simply stop
# generating a case for it. This test fails loudly on removal; new additions to
# _REMOTE_BLOCKED are fine (this is a floor, not an exact match).
_MUST_BLOCK_REMOTE = {
    "run_code", "run_shell", "write_file", "open_app",         # host mutation (J)
    "screenshot", "watch_screen", "get_clipboard",             # surveillance (L)
    "read_file", "list_dir", "search_files", "read_document",  # file exfiltration (L)
    "run_task",                                                # delegates to an unrestricted loop (R)
}


def test_remote_blocked_membership_is_pinned():
    missing = _MUST_BLOCK_REMOTE - agent._REMOTE_BLOCKED
    assert not missing, f"tools dropped out of _REMOTE_BLOCKED (security regression): {missing}"


@pytest.mark.parametrize("tool", sorted(agent._REMOTE_BLOCKED))
async def test_every_remote_blocked_tool_is_refused_remotely(tool, fake_acompletion):
    # Round 1: the model calls the tool from a remote origin. Round 2: after the
    # block is folded back, it produces a final reply.
    fake_acompletion.responses.append(make_tool_call_response(tool, {}, call_id="c1"))
    fake_acompletion.responses.append(make_text_response("I can't do that remotely, sir."))

    result = await agent.chat("do it", session_id="s", remote=True, origin="remote")

    # Refused before running or offering approval — never a _PENDING entry,
    # gated or not (the block branch sits before the _APPROVAL_REQUIRED check).
    assert result.approval is None
    assert tool not in result.tools_used
    assert len(agent._PENDING) == 0

    entries = await memory.get_audit_log()
    assert any(e["tool"] == tool and e["status"] == "blocked-remote" for e in entries)


@pytest.mark.parametrize("tool", sorted(agent._APPROVAL_REQUIRED))
async def test_every_approval_required_tool_pauses_locally(tool, fake_acompletion):
    fake_acompletion.responses.append(make_tool_call_response(tool, {}, call_id="c1"))

    result = await agent.chat("do it", session_id="s", remote=False, origin="local")

    # Local path: pauses for approval before executing, exactly one pending.
    assert result.approval is not None
    assert len(agent._PENDING) == 1
    assert result.tools_used == []  # nothing ran yet


async def test_autonomous_loop_is_unrestricted_so_run_task_must_be_remote_blocked(fake_acompletion):
    """The pairing that makes Milestone R sound: run_task's sub-agent loop is
    deliberately unrestricted (it offers ungated read/exfiltration tools like
    read_file so a local 'research my files' task works), therefore its only
    entry point — run_task — must be remote-blocked so that unrestricted loop is
    never reachable from a remote origin. Both halves are pinned here."""
    # Half 1: the loop offers ungated remote-blocked tools (e.g. read_file).
    fake_acompletion.responses.append(make_text_response("Nothing to do, sir."))
    await agent._run_autonomous_task("trivial goal")
    offered = {t["function"]["name"] for t in fake_acompletion.calls[0]["tools"]}
    ungated_remote_blocked = agent._REMOTE_BLOCKED - agent._APPROVAL_REQUIRED
    assert offered & ungated_remote_blocked, (
        "the autonomous loop no longer offers ungated remote-blocked tools — if "
        "the loop became restricted, revisit whether run_task still needs blocking"
    )

    # Half 2: run_task, the loop's only entry point, is remote-blocked.
    assert "run_task" in agent._REMOTE_BLOCKED
