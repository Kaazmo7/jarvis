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


async def test_chat_list_contacts_inline_tool(fake_acompletion):
    fake_acompletion.responses.append(make_tool_call_response("list_contacts", {}, call_id="call_1"))
    fake_acompletion.responses.append(make_text_response("No contacts saved, sir."))

    result = await agent.chat("who are my contacts?", session_id="test-session")

    assert result.reply == "No contacts saved, sir."
    assert result.tools_used == ["list_contacts"]
    assert len(fake_acompletion.calls) == 2


async def test_chat_list_notes_inline_tool(fake_acompletion):
    fake_acompletion.responses.append(make_tool_call_response("list_notes", {}, call_id="call_1"))
    fake_acompletion.responses.append(make_text_response("No notes saved, sir."))

    result = await agent.chat("any notes?", session_id="test-session")

    assert result.reply == "No notes saved, sir."
    assert result.tools_used == ["list_notes"]
    assert len(fake_acompletion.calls) == 2


async def test_chat_list_tasks_inline_tool(fake_acompletion):
    fake_acompletion.responses.append(make_tool_call_response("list_tasks", {}, call_id="call_1"))
    fake_acompletion.responses.append(make_text_response("No pending tasks, sir."))

    result = await agent.chat("any tasks?", session_id="test-session")

    assert result.reply == "No pending tasks, sir."
    assert result.tools_used == ["list_tasks"]
    assert len(fake_acompletion.calls) == 2


async def test_chat_with_image_builds_multimodal_content_and_uses_vision_model(fake_acompletion, isolated_db):
    fake_acompletion.responses.append(make_text_response("That's a cat, sir."))

    result = await agent.chat("what's this?", session_id="test-session", image_b64="ZmFrZQ==")

    assert result.reply == "That's a cat, sir."
    call_kwargs = fake_acompletion.calls[0]
    assert call_kwargs["model"] == f"ollama/{isolated_db.ollama_vision_model}"
    # Local models combine vision + tool-calling unreliably (observed
    # hallucinating tool calls instead of describing the image) — image
    # turns omit tools entirely rather than inherit that flakiness.
    assert "tools" not in call_kwargs
    assert "tool_choice" not in call_kwargs
    user_message = call_kwargs["messages"][-1]
    assert user_message["role"] == "user"
    assert user_message["content"] == [
        {"type": "text", "text": "what's this?"},
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,ZmFrZQ=="}},
    ]


async def test_clear_screen_watch_runs_inline(fake_acompletion):
    agent._SCREEN_WATCH = {"condition": "build done", "interval_seconds": 300, "last_checked": 0.0}
    fake_acompletion.responses.append(make_tool_call_response("clear_screen_watch", {}, call_id="call_1"))
    fake_acompletion.responses.append(make_text_response("Watch cancelled, sir."))
    result = await agent.chat("Cancel the watch", session_id="test-session")
    assert agent._SCREEN_WATCH is None
    assert result.reply == "Watch cancelled, sir."
