"""Milestone BA — session metadata for the sidebar Recent list: the sessions
table (seed + backfill migration), the save_message touch-upsert, auto-titling,
and the /sessions + session-aware /chat/history endpoints."""

import asyncio

import aiosqlite
import pytest
from fastapi.testclient import TestClient

import agent
import main
import memory
from auth import create_access_token
from config import get_settings
from tests.conftest import make_text_response


async def test_init_seeds_main_session_as_general(isolated_db):
    sessions = await memory.list_sessions()
    assert {"id": "main", "title": "General"} in [
        {"id": s["id"], "title": s["title"]} for s in sessions
    ]


async def test_init_does_not_backfill_stray_pre_ba_sessions(isolated_db):
    # Pre-BA message rows under a non-main session id (debug leftovers) must NOT
    # surface in the Recent list — only "main" carries the legacy history.
    async with aiosqlite.connect(isolated_db.db_path) as db:
        await db.execute(
            "INSERT INTO conversations (session_id, role, content) VALUES ('old', 'user', 'hi')"
        )
        await db.execute("DELETE FROM sessions WHERE id = 'old'")
        await db.commit()

    await memory.init_db()

    assert await memory.get_session_title("old") is None


async def test_save_message_materializes_and_touches_session(isolated_db):
    assert await memory.get_session_title("s-new") is None

    await memory.save_message("s-new", "user", "hello")

    assert await memory.get_session_title("s-new") == ""
    ids = [s["id"] for s in await memory.list_sessions()]
    assert "s-new" in ids


async def test_list_sessions_orders_by_last_activity(isolated_db):
    await memory.save_message("s-old", "user", "first")
    await memory.save_message("s-recent", "user", "second")
    # CURRENT_TIMESTAMP is second-resolution — separate the two explicitly.
    async with aiosqlite.connect(isolated_db.db_path) as db:
        await db.execute(
            "UPDATE sessions SET updated_at = datetime('now', '-1 hour') WHERE id = 's-old'"
        )
        await db.commit()

    ids = [s["id"] for s in await memory.list_sessions()]
    assert ids.index("s-recent") < ids.index("s-old")


async def test_set_and_get_session_title(isolated_db):
    await memory.save_message("s1", "user", "hi")
    await memory.set_session_title("s1", "Trip planning")
    assert await memory.get_session_title("s1") == "Trip planning"


@pytest.mark.real_title
async def test_maybe_title_names_untitled_session(fake_acompletion, isolated_db):
    await memory.save_message("s1", "user", "plan my trip to Japan")
    await memory.save_message("s1", "assistant", "Sure — when are you going?")
    fake_acompletion.responses.append(make_text_response("Japan trip planning"))

    await agent._maybe_title("s1", isolated_db)

    assert await memory.get_session_title("s1") == "Japan trip planning"


@pytest.mark.real_title
async def test_maybe_title_skips_titled_session(fake_acompletion, isolated_db):
    await memory.save_message("main", "user", "hi")
    await memory.save_message("main", "assistant", "hello")

    await agent._maybe_title("main", isolated_db)  # seeded 'General' — never renamed

    assert fake_acompletion.calls == []
    assert await memory.get_session_title("main") == "General"


@pytest.mark.real_title
async def test_maybe_title_waits_for_first_exchange(fake_acompletion, isolated_db):
    await memory.save_message("s1", "user", "hi")

    await agent._maybe_title("s1", isolated_db)

    assert fake_acompletion.calls == []
    assert await memory.get_session_title("s1") == ""


@pytest.mark.real_title
async def test_maybe_title_falls_back_to_first_user_message(fake_acompletion, isolated_db):
    await memory.save_message("s1", "user", "x" * 100)
    await memory.save_message("s1", "assistant", "ok")
    # No queued response — the completion raises and the fallback kicks in.

    await agent._maybe_title("s1", isolated_db)

    assert await memory.get_session_title("s1") == "x" * 60


@pytest.mark.real_title
async def test_chat_turn_titles_new_session(fake_acompletion, isolated_db):
    fake_acompletion.responses.append(make_text_response("Hello there."))
    fake_acompletion.responses.append(make_text_response("Greeting"))

    await agent.chat("hi", "s-fresh")

    assert await memory.get_session_title("s-fresh") == "Greeting"


def test_sessions_endpoint_requires_auth():
    with TestClient(main.app) as client:
        resp = client.get("/sessions")
    assert resp.status_code == 401


def test_sessions_endpoint_lists_sessions():
    token = create_access_token(get_settings())  # JWT note in test_main.py
    with TestClient(main.app) as client:
        resp = client.get("/sessions", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    sessions = resp.json()["sessions"]
    assert any(s["id"] == "main" and s["title"] == "General" for s in sessions)
    assert all("updated_at" in s for s in sessions)


def test_chat_history_accepts_session_id():
    asyncio.run(memory.save_message("s-a", "user", "in a"))
    asyncio.run(memory.save_message(main.DEFAULT_SESSION_ID, "user", "in main"))

    token = create_access_token(get_settings())
    with TestClient(main.app) as client:
        resp = client.get(
            "/chat/history", params={"session_id": "s-a"},
            headers={"Authorization": f"Bearer {token}"},
        )
    assert [m["content"] for m in resp.json()["messages"]] == ["in a"]
