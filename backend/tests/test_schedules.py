"""Milestone Z — recurring scheduled tasks (recurrence math, tool, loop, API).

schedule_task's approval + remote-block gating is covered by the parametrized
invariants in test_tool_gating.py (the flags are ToolDef-derived) plus its
_MUST_BLOCK_REMOTE floor entry — not re-tested here.
"""
import asyncio
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import main
import memory
import schedules
from auth import create_access_token
from config import get_settings


def _auth():
    # Same real-.env caveat as test_main.py — see the NOTE there.
    return {"Authorization": f"Bearer {create_access_token(get_settings())}"}


# --- recurrence math ---------------------------------------------------------


def test_next_run_daily_later_today():
    after = datetime(2026, 7, 6, 7, 0)  # a Monday, 07:00
    assert schedules.next_run("daily@08:00", after) == "2026-07-06T08:00:00"


def test_next_run_daily_rolls_to_tomorrow():
    after = datetime(2026, 7, 6, 9, 0)
    assert schedules.next_run("daily@08:00", after) == "2026-07-07T08:00:00"


def test_next_run_weekly():
    after = datetime(2026, 7, 6, 12, 0)  # Monday noon
    assert schedules.next_run("weekly@fri@17:30", after) == "2026-07-10T17:30:00"
    # Same weekday, time already past — next week.
    assert schedules.next_run("weekly@mon@08:00", after) == "2026-07-13T08:00:00"


@pytest.mark.parametrize("spec", [
    "hourly@05", "daily@25:00", "daily@08:60", "weekly@funday@08:00",
    "daily", "weekly@08:00", "cron * * * *", "",
])
def test_next_run_rejects_malformed_specs(spec):
    with pytest.raises(ValueError):
        schedules.next_run(spec)


# --- schedule_task tool ------------------------------------------------------


async def test_schedule_task_creates_row(isolated_db):
    reply = await schedules.schedule_task("summarize my week's spending", "Weekly@Fri@17:00")
    assert "created" in reply
    rows = await memory.list_schedules()
    assert len(rows) == 1
    assert rows[0]["prompt"] == "summarize my week's spending"
    assert rows[0]["schedule"] == "weekly@fri@17:00"  # normalized
    assert rows[0]["enabled"] is True
    assert rows[0]["next_run_at"] > datetime.now().isoformat()


async def test_schedule_task_rejects_bad_spec_without_row(isolated_db):
    reply = await schedules.schedule_task("x", "every 5 minutes")
    assert "Invalid schedule" in reply
    assert await memory.list_schedules() == []


# --- the launch loop ---------------------------------------------------------


async def test_due_schedule_launches_and_advances(isolated_db, monkeypatch):
    launched: list[tuple[str, str]] = []

    async def fake_launch(goal, origin="chat"):
        launched.append((goal, origin))

    monkeypatch.setattr(schedules.agent, "launch_task", fake_launch)
    past = (datetime.now() - timedelta(minutes=1)).isoformat(timespec="seconds")
    await memory.create_schedule("do the thing", "daily@08:00", past)

    await schedules.run_once()
    # Milestone AN — schedule-launched tasks carry origin=schedule.
    assert launched == [("do the thing", "schedule")]
    # next_run_at advanced into the future — the same tick can't double-fire.
    assert (await memory.list_schedules())[0]["next_run_at"] > datetime.now().isoformat()
    await schedules.run_once()
    assert launched == [("do the thing", "schedule")]


async def test_disabled_schedule_does_not_fire(isolated_db, monkeypatch):
    launched: list[tuple[str, str]] = []

    async def fake_launch(goal, origin="chat"):
        launched.append((goal, origin))

    monkeypatch.setattr(schedules.agent, "launch_task", fake_launch)
    past = (datetime.now() - timedelta(minutes=1)).isoformat(timespec="seconds")
    schedule_id = await memory.create_schedule("do the thing", "daily@08:00", past)
    await memory.set_schedule_enabled(schedule_id, False)

    await schedules.run_once()
    assert launched == []


# --- /schedules management API -----------------------------------------------


def test_schedules_api_list_toggle_delete():
    with TestClient(main.app) as client:
        first = schedules.next_run("daily@08:00")
        schedule_id = asyncio.run(memory.create_schedule("weekly report", "daily@08:00", first))

        listed = client.get("/schedules", headers=_auth()).json()
        row = next(s for s in listed if s["id"] == schedule_id)
        assert row["prompt"] == "weekly report" and row["enabled"] is True

        assert client.put(
            f"/schedules/{schedule_id}", json={"enabled": False}, headers=_auth()
        ).status_code == 200
        listed = client.get("/schedules", headers=_auth()).json()
        assert next(s for s in listed if s["id"] == schedule_id)["enabled"] is False

        assert client.delete(f"/schedules/{schedule_id}", headers=_auth()).status_code == 200
        assert client.delete(f"/schedules/{schedule_id}", headers=_auth()).status_code == 404


def test_schedules_api_requires_auth():
    with TestClient(main.app) as client:
        assert client.get("/schedules").status_code == 401
