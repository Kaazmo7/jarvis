import agent
import memory
from tests.conftest import make_text_response


async def _seed_messages(session_id, n):
    for i in range(n):
        role = "user" if i % 2 == 0 else "assistant"
        await memory.save_message(session_id, role, f"message {i}")


async def test_maybe_summarize_does_not_trigger_below_threshold(fake_acompletion, isolated_db):
    await _seed_messages("s1", 29)  # 29 - 20 = 9 aged-out messages, below the trigger of 10
    await agent._maybe_summarize("s1", isolated_db)
    assert fake_acompletion.calls == []
    assert await memory.get_summary("s1") == ""


async def test_maybe_summarize_triggers_at_threshold(fake_acompletion, isolated_db):
    await _seed_messages("s1", 30)  # 30 - 20 = 10 aged-out messages, meets the trigger
    fake_acompletion.responses.append(make_text_response("User discussed topic X."))

    await agent._maybe_summarize("s1", isolated_db)

    assert len(fake_acompletion.calls) == 1
    assert await memory.get_summary("s1") == "User discussed topic X."
    assert await memory.get_summary_cursor("s1") > 0


async def test_maybe_summarize_does_not_double_summarize_on_repeat_call(fake_acompletion, isolated_db):
    await _seed_messages("s1", 30)
    fake_acompletion.responses.append(make_text_response("First summary."))
    await agent._maybe_summarize("s1", isolated_db)
    cursor_after_first = await memory.get_summary_cursor("s1")

    # No new messages added — repeat call must be a no-op.
    await agent._maybe_summarize("s1", isolated_db)

    assert len(fake_acompletion.calls) == 1  # second call made no completion
    assert await memory.get_summary("s1") == "First summary."
    assert await memory.get_summary_cursor("s1") == cursor_after_first
