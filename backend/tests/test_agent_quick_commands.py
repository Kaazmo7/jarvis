"""Zero-LLM quick commands wired into agent.stream_chat/chat — the actual
integration point (quick_commands.py's own matching logic is tested in
isolation in test_quick_commands.py). Uses the real tools.timers (in-process,
cheap, same convention as test_timers.py) rather than mocking it, so this
also proves the bypass really never reaches fake_acompletion.
"""
import agent
import memory
from tools import timers as timers_tool


async def test_quick_command_bypasses_the_llm_entirely(fake_acompletion):
    try:
        result = await agent.chat("/timer 30 seconds", session_id="quick-session")

        assert result.tools_used == ["set_timer"]
        assert "Timer" in result.reply
        assert fake_acompletion.calls == []  # no LLM round-trip at all

        history = await memory.get_history("quick-session")
        assert history[-2]["role"] == "user"
        assert history[-2]["content"] == "/timer 30 seconds"
        assert history[-1]["role"] == "assistant"
        assert history[-1]["content"] == result.reply

        # No-LLM session titling — the raw message, not an LLM-generated title.
        assert await memory.get_session_title("quick-session") == "/timer 30 seconds"

        entries = await memory.get_audit_log()
        assert any(e["tool"] == "set_timer" for e in entries)
    finally:
        for info in list(timers_tool._timers.values()):
            info["task"].cancel()
        timers_tool._timers.clear()


async def test_non_matching_message_still_goes_through_the_llm(fake_acompletion):
    from tests.conftest import make_text_response

    fake_acompletion.responses.append(make_text_response("Good evening, sir."))
    result = await agent.chat("what's the capital of France", session_id="quick-session-2")
    assert result.reply == "Good evening, sir."
    assert len(fake_acompletion.calls) == 1
