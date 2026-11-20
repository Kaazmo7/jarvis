import agent
import memory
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


async def test_stream_emits_tool_start_before_tool_completion(fake_acompletion):
    fake_acompletion.responses.append(
        make_tool_call_response("list_reminders", {}, call_id="call_order")
    )
    fake_acompletion.responses.append(make_text_response("Nothing scheduled."))

    seen = [event async for event in agent.stream_chat("check reminders", "stream-order")]
    kinds = [event["type"] for event in seen]
    assert kinds.index("tool_start") < kinds.index("tool") < kinds.index("done")
    assert seen[kinds.index("tool_start")]["name"] == "list_reminders"


async def test_chat_round_exhaustion_fails_clean(fake_acompletion):
    # All 6 rounds keep returning tool calls so the loop never produces text.
    for i in range(6):
        fake_acompletion.responses.append(make_tool_call_response("list_reminders", {}, call_id=f"call_{i}"))

    result = await agent.chat("loop forever", session_id="test-session")

    assert result.reply == "I wasn't able to complete that — could you try rephrasing?"
    assert result.approval is None
    assert len(fake_acompletion.calls) == 6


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
    assert call_kwargs["model"] == f"ollama_chat/{isolated_db.ollama_vision_model}"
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
    # Milestone U follow-up (live-verified): without an explicit vision note,
    # llava deflects ("I don't have the capability to view images") instead
    # of describing the attached image, even with tool instructions dropped.
    assert agent._VISION_NOTE in call_kwargs["messages"][0]["content"]


async def test_clear_screen_watch_runs_inline(fake_acompletion):
    agent._SCREEN_WATCH = {"condition": "build done", "interval_seconds": 300, "last_checked": 0.0}
    fake_acompletion.responses.append(make_tool_call_response("clear_screen_watch", {}, call_id="call_1"))
    fake_acompletion.responses.append(make_text_response("Watch cancelled, sir."))
    result = await agent.chat("Cancel the watch", session_id="test-session")
    assert agent._SCREEN_WATCH is None
    assert result.reply == "Watch cancelled, sir."


async def test_evaluate_condition_yes_no(fake_acompletion):
    fake_acompletion.responses.append(make_text_response("YES"))
    assert await agent.evaluate_condition("it is raining") is True

    fake_acompletion.responses.append(make_text_response("No, it is not."))
    assert await agent.evaluate_condition("it is raining") is False


async def test_evaluate_condition_uses_tools_then_answers(fake_acompletion):
    fake_acompletion.responses.append(make_tool_call_response("list_reminders", {}, call_id="call_1"))
    fake_acompletion.responses.append(make_text_response("YES"))
    assert await agent.evaluate_condition("there is at least one reminder") is True
    # Approval-gated tools must not be offered to the background evaluator.
    for call in fake_acompletion.calls:
        offered = {t["function"]["name"] for t in call.get("tools", [])}
        assert not (offered & agent._APPROVAL_REQUIRED)


async def test_evaluate_condition_refuses_hallucinated_gated_tool(fake_acompletion, monkeypatch):
    # Gated tools aren't offered, but a hallucinated call must be refused —
    # _run_tool doesn't enforce approval, so evaluate_condition has to.
    executed = []

    async def recording_run_tool(name, args):
        executed.append(name)
        return "ran"

    monkeypatch.setattr(agent, "_run_tool", recording_run_tool)
    fake_acompletion.responses.append(
        make_tool_call_response("run_shell", {"command": "echo pwned"}, call_id="call_1")
    )
    fake_acompletion.responses.append(make_text_response("NO"))

    assert await agent.evaluate_condition("it is raining") is False
    assert executed == []  # the gated call never reached _run_tool
    # The refusal went back to the model as the tool result.
    tool_msgs = [
        m for m in fake_acompletion.calls[1]["messages"]
        if isinstance(m, dict) and m.get("role") == "tool"
    ]
    assert "requires user approval" in tool_msgs[-1]["content"]


async def test_get_system_stats_inline_tool():
    # psutil calls are real and fast — no mock needed.
    result = await agent._run_tool("get_system_stats", {})
    assert "CPU:" in result
    assert "RAM:" in result


async def test_chat_four_tool_rounds_succeeds(fake_acompletion):
    # Previously failed at round 3 with the "couldn't complete" message.
    for i in range(4):
        fake_acompletion.responses.append(
            make_tool_call_response("list_reminders", {}, call_id=f"call_{i}")
        )
    fake_acompletion.responses.append(make_text_response("All done, sir."))

    result = await agent.chat("do a lot", session_id="test-session")

    assert result.reply == "All done, sir."
    assert len(fake_acompletion.calls) == 5


async def test_delete_task_inline_tool(fake_acompletion):
    task_id = await memory.create_task("to remove")
    fake_acompletion.responses.append(
        make_tool_call_response("delete_task", {"task_id": task_id}, call_id="call_1")
    )
    fake_acompletion.responses.append(make_text_response("Task deleted, sir."))

    result = await agent.chat("delete that task", session_id="test-session")

    assert result.reply == "Task deleted, sir."
    assert result.tools_used == ["delete_task"]
    tasks = await memory.list_tasks("all")
    assert not any(t["id"] == task_id for t in tasks)
