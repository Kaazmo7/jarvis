import agent
import tools
from tests.conftest import make_text_response, make_tool_call_response

FAKE_B64 = "iVBORw0KGgoAAAANSUhEUg" * 50  # base64-shaped: long, no spaces


async def test_generate_image_success_threads_image_to_result(fake_acompletion, monkeypatch):
    async def fake_generate(prompt):
        return FAKE_B64

    monkeypatch.setitem(tools.TOOLS, "generate_image", fake_generate)
    fake_acompletion.responses.append(
        make_tool_call_response("generate_image", {"prompt": "a red apple"}, call_id="call_1")
    )
    fake_acompletion.responses.append(make_text_response("Here you are, sir."))

    result = await agent.chat("draw an apple", session_id="test-session")

    assert result.reply == "Here you are, sir."
    assert result.images == [FAKE_B64]
    assert result.tools_used == ["generate_image"]
    # The model must never see the base64 payload — only a short confirmation.
    messages = fake_acompletion.calls[1]["messages"]
    tool_msgs = [m for m in messages if isinstance(m, dict) and m.get("role") == "tool"]
    assert tool_msgs[-1]["content"] == "Image generated and shown to the user."


async def test_generate_image_failure_passes_error_through(fake_acompletion, monkeypatch):
    async def fake_generate(prompt):
        return "Image generation is not available — torch/diffusers are not installed."

    monkeypatch.setitem(tools.TOOLS, "generate_image", fake_generate)
    fake_acompletion.responses.append(
        make_tool_call_response("generate_image", {"prompt": "a red apple"}, call_id="call_1")
    )
    fake_acompletion.responses.append(make_text_response("Apologies, sir."))

    result = await agent.chat("draw an apple", session_id="test-session")

    assert result.images == []
    messages = fake_acompletion.calls[1]["messages"]
    tool_msgs = [m for m in messages if isinstance(m, dict) and m.get("role") == "tool"]
    assert "not available" in tool_msgs[-1]["content"]
