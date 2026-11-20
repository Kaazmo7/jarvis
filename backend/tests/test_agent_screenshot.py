import agent
from tests.conftest import make_text_response, make_tool_call_response


async def test_screenshot_approval_injects_synthetic_image_message(fake_acompletion, monkeypatch, isolated_db):
    fake_acompletion.responses.append(make_tool_call_response("screenshot", {}, call_id="call_1"))

    result = await agent.chat("what's on my screen?", session_id="test-session")

    assert result.approval is not None
    # _rich_detail: describer line + exact call signature (tool-call transparency)
    assert result.approval.description == "Capture a screenshot of the desktop\nscreenshot({})"
    approval_id = result.approval.id

    async def fake_run_tool(name, args):
        assert name == "screenshot"
        return "ZmFrZS1wbmc="  # fake base64 payload, never a real mss capture in tests

    monkeypatch.setattr(agent, "_run_tool", fake_run_tool)
    fake_acompletion.responses.append(make_text_response("I see a terminal window open, sir."))

    resumed = await agent.resolve_approval(approval_id, approved=True)

    assert resumed.reply == "I see a terminal window open, sir."
    assert resumed.tools_used == ["screenshot"]

    messages = fake_acompletion.calls[-1]["messages"]
    tool_msg, image_msg = messages[-2], messages[-1]
    assert tool_msg == {"role": "tool", "tool_call_id": "call_1", "content": "Screenshot captured."}
    assert image_msg["role"] == "user"
    assert image_msg["content"][1] == {
        "type": "image_url",
        "image_url": {"url": "data:image/png;base64,ZmFrZS1wbmc="},
    }
    # The round that sees the image switched to the vision model and dropped
    # tools (same vision+tools reliability fix as chat()'s image path).
    assert fake_acompletion.calls[-1]["model"] == f"ollama_chat/{isolated_db.ollama_vision_model}"
    assert "tools" not in fake_acompletion.calls[-1]
    assert "tool_choice" not in fake_acompletion.calls[-1]
    # Milestone U — the system message for the vision round also drops the tool
    # instructions (which otherwise re-prime the model to emit tool-call JSON).
    system_content = fake_acompletion.calls[-1]["messages"][0]["content"]
    assert agent._TOOL_INSTRUCTIONS not in system_content
    # A distinctive phrase from the instructions is gone, but the base persona
    # prompt is intact.
    assert "Use screenshot to capture" not in system_content
    assert "You are Jarvis" in system_content
    # Milestone U follow-up (live-verified): without this note, llava deflects
    # ("I don't have the capability to view images") instead of describing
    # the screenshot even with the tool instructions already stripped.
    assert agent._VISION_NOTE in system_content


async def test_screenshot_denial_does_not_inject_image_message(fake_acompletion, monkeypatch):
    fake_acompletion.responses.append(make_tool_call_response("screenshot", {}, call_id="call_1"))
    result = await agent.chat("what's on my screen?", session_id="test-session")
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
    assert resumed.tools_used == []
    # Denial only ever appends one plain-text tool-result message — never the
    # two-message (text + synthetic image) shape the approved path produces.
    messages = fake_acompletion.calls[-1]["messages"]
    assert messages[-1] == {
        "role": "tool",
        "tool_call_id": "call_1",
        "content": "User denied permission to run screenshot.",
    }
