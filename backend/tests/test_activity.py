import asyncio

from fastapi.testclient import TestClient

import activity
import events
import main
import memory
from auth import create_access_token
from config import get_settings


async def test_activity_idempotency_read_delete_and_retention():
    first, created = await memory.create_activity_item(
        "reminder", "Reminder", "Stand up", "info", "reminder:1"
    )
    duplicate, created_again = await memory.create_activity_item(
        "reminder", "Changed", "Changed", "warning", "reminder:1"
    )
    assert created is True
    assert created_again is False
    assert duplicate == first

    for i in range(201):
        await memory.create_activity_item(
            "test", f"Item {i}", str(i), "info", f"test:{i}"
        )
    items = await memory.list_activity_items()
    assert len(items) == 200
    assert items[0]["source_key"] == "test:200"
    assert await memory.unread_activity_count() == 200
    assert await memory.read_all_activity() == 200
    assert await memory.unread_activity_count() == 0
    assert await memory.delete_activity_item(items[0]["id"]) is True
    assert await memory.delete_activity_item(items[0]["id"]) is False


async def test_record_broadcasts_only_new_item():
    class Socket:
        def __init__(self):
            self.sent = []

        async def send_json(self, event):
            self.sent.append(event)

    socket = Socket()
    events.subscribe(socket)
    try:
        await activity.record("timer", "Done", "Tea", "success", "timer:1:x")
        await activity.record("timer", "Done", "Tea", "success", "timer:1:x")
    finally:
        events.unsubscribe(socket)
    assert len(socket.sent) == 1
    assert socket.sent[0]["type"] == "activity_created"


def test_activity_routes_require_auth_and_return_running_tasks():
    asyncio.run(memory.create_activity_item(
        "reminder", "Reminder", "Stand up", "info", "reminder:route"
    ))
    token = create_access_token(get_settings())
    headers = {"Authorization": f"Bearer {token}"}

    with TestClient(main.app) as client:
        asyncio.run(memory.create_running_task("research", "chat"))
        assert client.get("/activity").status_code == 401
        response = client.get("/activity", headers=headers)
        assert response.status_code == 200
        assert response.json()["unread_count"] == 1
        assert response.json()["running_tasks"][0]["goal"] == "research"
        item_id = response.json()["items"][0]["id"]
        assert client.post("/activity/read-all", headers=headers).json()["updated"] == 1
        assert client.delete(f"/activity/{item_id}", headers=headers).status_code == 200
        assert client.delete(f"/activity/{item_id}", headers=headers).status_code == 404
