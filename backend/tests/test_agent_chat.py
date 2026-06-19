import agent
from tests.conftest import make_text_response, make_tool_call_response


async def test_chat_happy_path_no_tools(fake_acompletion):
    fake_acompletion.responses.append(make_text_response("Good evening, sir."))

    result = await agent.chat("hello", session_id="test-session")

    assert result.reply == "Good evening, sir."
    assert result.approval is None
    assert result.tools_used == []
    assert len(fake_acompletion.calls) == 1


async def test_chat_runs_a_non_gated_tool_then_replies(fake_acompletion):
    fake_acompletion.responses.append(make_tool_call_response("list_reminders", {}, call_id="call_1"))
    fake_acompletion.responses.append(make_text_response("No reminders, sir."))

    result = await agent.chat("any reminders?", session_id="test-session")

    assert result.reply == "No reminders, sir."
    assert result.tools_used == ["list_reminders"]
    assert len(fake_acompletion.calls) == 2


async def test_chat_round_exhaustion_fails_clean(fake_acompletion):
    # All 3 rounds keep returning tool calls for a non-approval-gated tool so
    # the loop never produces a final text reply.
    for i in range(3):
        fake_acompletion.responses.append(make_tool_call_response("list_reminders", {}, call_id=f"call_{i}"))

    result = await agent.chat("loop forever", session_id="test-session")

    assert result.reply == "I wasn't able to complete that — could you try rephrasing?"
    assert result.approval is None
    assert len(fake_acompletion.calls) == 3
