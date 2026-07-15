import asyncio

from fastapi.testclient import TestClient

import main
import memory
from auth import create_access_token
from config import get_settings
from tools import timers


async def test_active_timers_snapshot_sorted():
    timers._timers.clear()
    try:
        timers._timers[2] = {"id": 2, "label": "tea", "ends_at": "2026-07-15T18:00:00"}
        timers._timers[1] = {"id": 1, "label": "", "ends_at": "2026-07-15T17:00:00"}
        snapshot = timers.active_timers()
        assert [t["id"] for t in snapshot] == [1, 2]
        assert snapshot[0] == {"id": 1, "label": "", "ends_at": "2026-07-15T17:00:00"}
    finally:
        timers._timers.clear()


def test_scheduled_route_aggregates_and_requires_auth():
    asyncio.run(memory.create_reminder("stand up", "2026-07-15T17:30:00"))
    asyncio.run(memory.create_schedule("weekly recap", "weekly@fri@17:00", "2026-07-17T17:00:00"))
    timers._timers.clear()
    timers._timers[1] = {"id": 1, "label": "pasta", "ends_at": "2026-07-15T17:10:00"}

    token = create_access_token(get_settings())
    headers = {"Authorization": f"Bearer {token}"}
    try:
        with TestClient(main.app) as client:
            assert client.get("/scheduled").status_code == 401
            body = client.get("/scheduled", headers=headers).json()
            assert body["reminders"][0]["message"] == "stand up"
            assert body["schedules"][0]["schedule"] == "weekly@fri@17:00"
            assert body["timers"][0]["label"] == "pasta"
    finally:
        timers._timers.clear()


def test_reminder_cancel_route_idempotent():
    reminder_id = asyncio.run(memory.create_reminder("drink water", "2026-07-15T17:30:00"))
    token = create_access_token(get_settings())
    headers = {"Authorization": f"Bearer {token}"}

    with TestClient(main.app) as client:
        assert client.delete(f"/reminders/{reminder_id}").status_code == 401
        assert client.delete(f"/reminders/{reminder_id}", headers=headers).status_code == 200
        assert client.delete(f"/reminders/{reminder_id}", headers=headers).status_code == 404
