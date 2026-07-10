import time

import pytest

import agent
from tests.conftest import make_text_response, make_tool_call_response


async def test_approval_pause_then_approve_and_resume(fake_acompletion, monkeypatch):
    # Round 1: model wants to run a shell command — must pause for approval.
    fake_acompletion.responses.append(
        make_tool_call_response("run_shell", {"command": "echo hi"}, call_id="call_1")
    )

    result = await agent.chat("run echo hi", session_id="test-session")

    assert result.reply is None
    assert result.approval is not None
    assert "echo hi" in result.approval.description
    assert result.tools_used == []  # nothing executed yet
    assert len(agent._PENDING) == 1
    approval_id = result.approval.id

    # Stub out the actual shell execution — this test exercises only the
    # state machine, not tools/computer.py's real subprocess call.
    async def fake_run_tool(name, args):
        assert name == "run_shell"
        return "hi"

    monkeypatch.setattr(agent, "_run_tool", fake_run_tool)

    # Round 2 (post-approval): model is satisfied with the tool result.
    fake_acompletion.responses.append(make_text_response("Done, sir."))

    resumed = await agent.resolve_approval(approval_id, approved=True)

    assert resumed.reply == "Done, sir."
    assert resumed.tools_used == ["run_shell"]
    assert approval_id not in agent._PENDING
    assert len(fake_acompletion.calls) == 2


async def test_approval_denied_does_not_run_tool(fake_acompletion, monkeypatch):
    fake_acompletion.responses.append(
        make_tool_call_response("run_shell", {"command": "rm -rf /"}, call_id="call_1")
    )
    result = await agent.chat("delete everything", session_id="test-session")
    approval_id = result.approval.id

    called = False

    async def fake_run_tool(name, args):
        nonlocal called
        called = True
        return "should never run"

    monkeypatch.setattr(agent, "_run_tool", fake_run_tool)

    fake_acompletion.responses.append(make_text_response("Understood, sir."))
    resumed = await agent.resolve_approval(approval_id, approved=False)

    assert called is False
    assert resumed.tools_used == []  # resolve_approval only appends on the approved branch


async def test_resolve_approval_unknown_id_raises():
    with pytest.raises(ValueError):
        await agent.resolve_approval("not-a-real-id", approved=True)


def test_discard_pending_removes_entry(fake_acompletion):
    # Milestone S — the device-disconnect cleanup hook.
    agent._PENDING["abc"] = agent._PendingApproval(state=None, tool_call=None)
    agent.discard_pending("abc")
    assert "abc" not in agent._PENDING
    agent.discard_pending("abc")  # idempotent — no KeyError on a second call


async def test_expired_pending_is_rejected_on_resolve(fake_acompletion):
    # Milestone S — an entry older than the TTL must not be resolvable, even if
    # the lazy sweep hasn't run (no new approval created since).
    fake_acompletion.responses.append(
        make_tool_call_response("run_shell", {"command": "echo hi"}, call_id="call_1")
    )
    result = await agent.chat("run echo hi", session_id="s")
    approval_id = result.approval.id

    agent._PENDING[approval_id].created_at = time.monotonic() - (agent._PENDING_TTL_SECONDS + 1)

    with pytest.raises(ValueError):
        await agent.resolve_approval(approval_id, approved=True)


async def test_new_approval_evicts_expired_pending(fake_acompletion):
    # Milestone S — inserting a new pending sweeps ones past the TTL, bounding
    # _PENDING without a background loop.
    fake_acompletion.responses.append(
        make_tool_call_response("run_shell", {"command": "echo one"}, call_id="call_1")
    )
    first = await agent.chat("run echo one", session_id="s")
    stale_id = first.approval.id
    agent._PENDING[stale_id].created_at = time.monotonic() - (agent._PENDING_TTL_SECONDS + 1)

    fake_acompletion.responses.append(
        make_tool_call_response("run_shell", {"command": "echo two"}, call_id="call_2")
    )
    second = await agent.chat("run echo two", session_id="s")

    assert stale_id not in agent._PENDING  # swept on the new insert
    assert second.approval.id in agent._PENDING
    assert len(agent._PENDING) == 1


async def test_watch_screen_requires_approval(fake_acompletion):
    fake_acompletion.responses.append(
        make_tool_call_response("watch_screen", {"condition": "build finished", "interval_seconds": 300}, call_id="call_1")
    )
    result = await agent.chat("Watch for build", session_id="test-session")
    assert result.approval is not None
    assert "build finished" in result.approval.description
    assert agent._SCREEN_WATCH is None  # not set until approved


async def test_browser_navigate_requires_approval(fake_acompletion):
    fake_acompletion.responses.append(
        make_tool_call_response("browser_navigate", {"url": "https://example.com"}, call_id="call_1")
    )
    result = await agent.chat("Go to example.com", session_id="test-session")
    assert result.approval is not None
    assert "example.com" in result.approval.description


async def test_discord_send_requires_approval(fake_acompletion):
    fake_acompletion.responses.append(
        make_tool_call_response("discord_send", {"message": "Dinner at 7?"}, call_id="call_1")
    )
    result = await agent.chat("Tell them dinner is at 7", session_id="test-session")
    assert result.approval is not None
    # The full message text is what the user approves — it must be visible.
    assert "Dinner at 7?" in result.approval.description
    assert "default channel" in result.approval.description


async def test_send_email_requires_approval(fake_acompletion):
    # Milestone M — outbound email is the prompt-injection checkpoint.
    # Seed a real draft (in-memory only, no network) so the approval prompt
    # can show recipient + subject.
    from tools.email import _get_provider

    draft_id = _get_provider().draft("bob@example.com", "Lunch plans", "the secret body")
    fake_acompletion.responses.append(
        make_tool_call_response("send_email", {"draft_id": draft_id}, call_id="call_1")
    )
    result = await agent.chat("Send that email", session_id="test-session")
    assert result.approval is not None
    assert len(agent._PENDING) == 1
    # Recipient and subject are what the user approves — never the body,
    # which may be attacker-shaped text the model was injected with.
    assert "bob@example.com" in result.approval.description
    assert "Lunch plans" in result.approval.description
    assert "the secret body" not in result.approval.description
