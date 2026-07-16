"""Milestone AU — one interactive turn at a time.

The turn lock's invariants, model-free: concurrent turns serialize instead of
interleaving history, a pending approval never holds the lock, and an
abandoned/cancelled stream saves the partial reply (marked "[interrupted]")
and releases the lock for the next turn.
"""
import asyncio

import litellm

import agent
import main
import memory
from tests.conftest import (
    _response_as_stream,
    make_text_response,
    make_tool_call_response,
)


async def _history(session_id: str = "test-session") -> list[tuple[str, str]]:
    return [(m["role"], m["content"]) for m in await memory.get_history(session_id)]


async def test_concurrent_turns_serialize(monkeypatch):
    gate = asyncio.Event()
    llm_calls: list[str] = []

    async def fake(**kwargs):
        user_msg = str(kwargs["messages"][-1]["content"])
        llm_calls.append(user_msg)
        if user_msg == "first":
            await gate.wait()  # hold the first turn open mid-LLM-call
            return _response_as_stream(make_text_response("first reply"))
        return _response_as_stream(make_text_response("second reply"))

    monkeypatch.setattr(litellm, "acompletion", fake)

    t1 = asyncio.create_task(agent.chat("first", session_id="test-session"))
    while not llm_calls:  # t1 is now inside its LLM call, holding the lock
        await asyncio.sleep(0.01)
    t2 = asyncio.create_task(agent.chat("second", session_id="test-session"))
    await asyncio.sleep(0.05)

    # The second turn must not have entered the turn body while the first is
    # in flight: no user message saved, no LLM call made — previously both
    # happened immediately and the histories interleaved.
    assert llm_calls == ["first"]
    assert await _history() == [("user", "first")]

    gate.set()
    r1 = await asyncio.wait_for(t1, timeout=5)
    r2 = await asyncio.wait_for(t2, timeout=5)
    assert r1.reply == "first reply"
    assert r2.reply == "second reply"
    assert await _history() == [
        ("user", "first"),
        ("assistant", "first reply"),
        ("user", "second"),
        ("assistant", "second reply"),
    ]


async def test_pending_approval_does_not_hold_the_lock(fake_acompletion):
    fake_acompletion.responses.append(
        make_tool_call_response(
            "send_email", {"to": "bob@example.com", "subject": "hi", "body": "hello"}
        )
    )
    r1 = await asyncio.wait_for(agent.chat("email bob", session_id="test-session"), timeout=5)
    assert r1.approval is not None

    # The approval is pending, yet a new turn runs to completion — the lock was
    # released when the first stream ended at the approval event (it must never
    # wait on a human).
    fake_acompletion.responses.append(make_text_response("Hello, sir."))
    r2 = await asyncio.wait_for(agent.chat("hello", session_id="test-session"), timeout=5)
    assert r2.reply == "Hello, sir."

    # And the pending approval still resolves normally afterwards.
    fake_acompletion.responses.append(make_text_response("Understood — not sending it."))
    r3 = await asyncio.wait_for(agent.resolve_approval(r1.approval.id, approved=False), timeout=5)
    assert r3.reply == "Understood — not sending it."


async def test_cancelled_stream_saves_partial_and_releases_lock(fake_acompletion):
    fake_acompletion.responses.append(make_text_response("The full reply, sir."))

    stream = main._hud_chat_stream(agent.stream_chat("hi", "test-session"), "test-session")
    first = await stream.__anext__()  # first token chunk reached the client
    assert '"type": "token"' in first["data"]
    await stream.aclose()  # the client stopped / the tab closed

    history = await memory.get_history("test-session")
    assert history[-1]["role"] == "assistant"
    assert history[-1]["content"].endswith(" [interrupted]")
    partial = history[-1]["content"].removesuffix(" [interrupted]")
    assert partial and "The full reply, sir.".startswith(partial)

    # The turn lock is free — the next turn proceeds immediately.
    fake_acompletion.responses.append(make_text_response("Next turn."))
    r = await asyncio.wait_for(agent.chat("again", session_id="test-session"), timeout=5)
    assert r.reply == "Next turn."


async def test_settled_stream_close_saves_no_interrupted_row(fake_acompletion):
    fake_acompletion.responses.append(make_text_response("Done reply."))

    stream = main._hud_chat_stream(agent.stream_chat("hi", "test-session"), "test-session")
    async for wrapped in stream:
        if '"type": "done"' in wrapped["data"]:
            break  # stop exactly after the terminal event, before exhaustion
    await stream.aclose()

    # The reply was already saved by the normal done path — closing the
    # suspended generator afterwards must not add an "[interrupted]" row.
    assert await _history() == [("user", "hi"), ("assistant", "Done reply.")]
