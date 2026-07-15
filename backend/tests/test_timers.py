"""Milestone Y — voice timers (in-process, event-publishing)."""
import asyncio

import pytest

import events
import memory
from tools import timers


class _Subscriber:
    def __init__(self):
        self.received: list[dict] = []

    async def send_json(self, event: dict) -> None:
        self.received.append(event)


@pytest.fixture(autouse=True)
def clean_timers():
    events._subscribers.clear()
    yield
    for info in list(timers._timers.values()):
        info["task"].cancel()
    timers._timers.clear()
    events._subscribers.clear()


async def test_set_timer_publishes_and_fires():
    sub = _Subscriber()
    events.subscribe(sub)

    result = await timers.set_timer(1, "tea")
    assert "set" in result and "tea" in result
    assert sub.received[0]["type"] == "timer_set"
    assert sub.received[0]["label"] == "tea"

    await asyncio.sleep(1.2)
    done = [e for e in sub.received if e["type"] == "timer_done"]
    assert len(done) == 1
    assert done[0]["message"] == "Timer done: tea"
    assert timers._timers == {}
    activity_items = await memory.list_activity_items()
    assert activity_items[0]["kind"] == "timer"
    assert activity_items[0]["severity"] == "success"


async def test_cancel_timer_stops_the_fire():
    sub = _Subscriber()
    events.subscribe(sub)

    await timers.set_timer(1)
    timer_id = sub.received[0]["id"]
    result = await timers.cancel_timer(timer_id)
    assert "cancelled" in result

    await asyncio.sleep(1.2)
    kinds = [e["type"] for e in sub.received]
    assert "timer_cancelled" in kinds
    assert "timer_done" not in kinds
    assert await timers.list_timers() == "No active timers."


async def test_list_timers_shows_remaining():
    await timers.set_timer(120, "laundry")
    listing = await timers.list_timers()
    assert "laundry" in listing
    assert "minute" in listing


async def test_cancel_unknown_timer():
    assert "No active timer" in await timers.cancel_timer(999)


async def test_set_timer_rejects_nonpositive_duration():
    sub = _Subscriber()
    events.subscribe(sub)
    result = await timers.set_timer(0)
    assert "positive" in result
    assert sub.received == []
