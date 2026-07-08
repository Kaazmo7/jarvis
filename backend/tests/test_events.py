import asyncio
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import events
import main
import memory
from auth import create_access_token
from config import get_settings


@pytest.fixture(autouse=True)
def clear_subscribers():
    events._subscribers.clear()
    events._wake.clear()
    yield
    events._subscribers.clear()
    events._wake.clear()


def _token() -> str:
    # Same real-.env caveat as test_main.py — see the NOTE there.
    return create_access_token(get_settings())


def test_events_rejects_missing_token():
    with TestClient(main.app) as client:
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect("/events"):
                pass
    assert exc.value.code == 1008


def test_events_rejects_invalid_token():
    with TestClient(main.app) as client:
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect("/events?token=garbage"):
                pass
    assert exc.value.code == 1008


def test_events_delivers_briefing_backlog_once():
    with TestClient(main.app) as client:
        asyncio.run(memory.create_briefing("Good morning, sir."))
        with client.websocket_connect(f"/events?token={_token()}") as ws:
            event = ws.receive_json()
    assert event["type"] == "briefing"
    assert event["content"] == "Good morning, sir."
    # Delivered on push — the row is no longer in the offline buffer.
    assert asyncio.run(memory.get_due_briefings()) == []


def test_events_delivers_due_reminder():
    past = (datetime.now() - timedelta(minutes=1)).isoformat()
    with TestClient(main.app) as client:
        asyncio.run(memory.create_reminder("Stand up, sir.", past))
        with client.websocket_connect(f"/events?token={_token()}") as ws:
            event = ws.receive_json()
    assert event["type"] == "reminder"
    assert event["message"] == "Stand up, sir."
    assert asyncio.run(memory.get_due_reminders()) == []


def test_events_delivers_task_result():
    with TestClient(main.app) as client:
        asyncio.run(memory.create_task_result("research arc reactors", "Done. Three designs found."))
        with client.websocket_connect(f"/events?token={_token()}") as ws:
            event = ws.receive_json()
    assert event["type"] == "task_result"
    assert event["goal"] == "research arc reactors"
    assert event["content"] == "Done. Three designs found."
    assert asyncio.run(memory.get_due_task_results()) == []


async def test_publish_drops_dead_subscribers():
    class DeadSocket:
        async def send_json(self, event):
            raise RuntimeError("client went away")

    class LiveSocket:
        def __init__(self):
            self.sent = []

        async def send_json(self, event):
            self.sent.append(event)

    dead, live = DeadSocket(), LiveSocket()
    events.subscribe(dead)
    events.subscribe(live)
    await events.publish({"type": "reminder", "message": "hi"})
    assert live.sent == [{"type": "reminder", "message": "hi"}]
    assert dead not in events._subscribers
    assert live in events._subscribers
