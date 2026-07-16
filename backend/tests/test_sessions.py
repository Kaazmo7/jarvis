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


# --- Milestone BE — conversation management: delete, rename, search ---


async def test_delete_session_removes_history_and_summary(isolated_db):
    await memory.save_message("s-del", "user", "hello")
    await memory.save_message("s-del", "assistant", "hi")
    await memory.save_summary("s-del", "a summary", 2)

    assert await memory.delete_session("s-del") is True

    assert await memory.get_session_title("s-del") is None
    assert await memory.get_history("s-del") == []
    assert await memory.get_summary("s-del") == ""


async def test_delete_session_unknown_returns_false(isolated_db):
    assert await memory.delete_session("never-existed") is False


async def test_search_sessions_matches_title_and_content(isolated_db):
    await memory.save_message("s-title", "user", "hello")
    await memory.set_session_title("s-title", "Japan trip")
    await memory.save_message("s-content", "user", "book flights to Tokyo")

    assert [s["id"] for s in await memory.search_sessions("japan")] == ["s-title"]
    assert [s["id"] for s in await memory.search_sessions("tokyo")] == ["s-content"]
    assert await memory.search_sessions("no such thing") == []


async def test_search_sessions_escapes_like_wildcards(isolated_db):
    await memory.save_message("s-1", "user", "hello")
    await memory.save_message("s-2", "user", "100% done")

    assert [s["id"] for s in await memory.search_sessions("100%")] == ["s-2"]


async def test_search_sessions_covers_sessions_beyond_recent_list(isolated_db):
    # 21 fresher sessions push s-buried out of the 20-row Recent list; search
    # must still find it.
    await memory.save_message("s-buried", "user", "the xyzzy incident")
    async with aiosqlite.connect(isolated_db.db_path) as db:
        await db.execute(
            "UPDATE sessions SET updated_at = datetime('now', '-1 day') WHERE id = 's-buried'"
        )
        await db.commit()
    for i in range(21):
        await memory.save_message(f"s-filler-{i}", "user", "noise")

    assert "s-buried" not in [s["id"] for s in await memory.list_sessions()]
    assert "s-buried" in [s["id"] for s in await memory.search_sessions("xyzzy")]


def test_sessions_endpoint_search_param():
    asyncio.run(memory.save_message("s-q", "user", "about quasars"))

    token = create_access_token(get_settings())
    with TestClient(main.app) as client:
        resp = client.get(
            "/sessions", params={"q": "quasar"},
            headers={"Authorization": f"Bearer {token}"},
        )
    assert [s["id"] for s in resp.json()["sessions"]] == ["s-q"]


def test_rename_endpoint_requires_auth():
    with TestClient(main.app) as client:
        resp = client.patch("/sessions/main", json={"title": "X"})
    assert resp.status_code == 401


def test_rename_endpoint_renames_session():
    asyncio.run(memory.save_message("s-r", "user", "hi"))

    token = create_access_token(get_settings())
    with TestClient(main.app) as client:
        resp = client.patch(
            "/sessions/s-r", json={"title": "  Trip planning  "},
            headers={"Authorization": f"Bearer {token}"},
        )
    assert resp.status_code == 200
    assert resp.json()["title"] == "Trip planning"
    assert asyncio.run(memory.get_session_title("s-r")) == "Trip planning"


def test_rename_endpoint_allows_main():
    token = create_access_token(get_settings())
    with TestClient(main.app) as client:
        resp = client.patch(
            "/sessions/main", json={"title": "Home base"},
            headers={"Authorization": f"Bearer {token}"},
        )
    assert resp.status_code == 200
    assert asyncio.run(memory.get_session_title("main")) == "Home base"


def test_rename_endpoint_rejects_blank_title():
    token = create_access_token(get_settings())
    with TestClient(main.app) as client:
        resp = client.patch(
            "/sessions/main", json={"title": "   "},
            headers={"Authorization": f"Bearer {token}"},
        )
    assert resp.status_code == 400


def test_rename_endpoint_unknown_session_404():
    token = create_access_token(get_settings())
    with TestClient(main.app) as client:
        resp = client.patch(
            "/sessions/nope", json={"title": "X"},
            headers={"Authorization": f"Bearer {token}"},
        )
    assert resp.status_code == 404


def test_delete_endpoint_requires_auth():
    with TestClient(main.app) as client:
        resp = client.delete("/sessions/s-x")
    assert resp.status_code == 401


def test_delete_endpoint_deletes_session():
    asyncio.run(memory.save_message("s-d", "user", "bye"))

    token = create_access_token(get_settings())
    with TestClient(main.app) as client:
        resp = client.delete(
            "/sessions/s-d", headers={"Authorization": f"Bearer {token}"}
        )
    assert resp.status_code == 200
    assert asyncio.run(memory.get_session_title("s-d")) is None
    assert asyncio.run(memory.get_history("s-d")) == []


def test_delete_endpoint_blocks_main():
    token = create_access_token(get_settings())
    with TestClient(main.app) as client:
        resp = client.delete(
            "/sessions/main", headers={"Authorization": f"Bearer {token}"}
        )
    assert resp.status_code == 400
    assert asyncio.run(memory.get_session_title("main")) == "General"


def test_delete_endpoint_unknown_session_404():
    token = create_access_token(get_settings())
    with TestClient(main.app) as client:
        resp = client.delete(
            "/sessions/nope", headers={"Authorization": f"Bearer {token}"}
        )
    assert resp.status_code == 404
