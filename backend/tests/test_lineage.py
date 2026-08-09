"""Milestone BG — message lineage: the parent_id/active_leaf_id schema and
backfill migration, path-based history, retry/edit forking, and the
/chat/retry, /chat/edit, /chat/branch endpoints."""

import asyncio

import aiosqlite
import pytest
from fastapi.testclient import TestClient

import agent
import config
import main
import memory
from auth import create_access_token
from config import get_settings
from tests.conftest import make_text_response


# --- migration ----------------------------------------------------------------


async def test_migration_backfills_linear_chains_and_leaves(tmp_path, monkeypatch):
    """A pre-BG database (no parent_id, no active_leaf_id) comes out of init_db
    with every session a single linear chain and its newest message as leaf."""
    settings = config.Settings(db_path=str(tmp_path / "old.db"))
    monkeypatch.setattr(memory, "get_settings", lambda: settings)
    async with aiosqlite.connect(tmp_path / "old.db") as db:
        await db.execute(
            "CREATE TABLE conversations ("
            " id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL,"
            " role TEXT NOT NULL, content TEXT NOT NULL,"
            " created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"
        )
        await db.execute(
            "CREATE TABLE sessions ("
            " id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '',"
            " created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,"
            " updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"
        )
        for sid, role, content in [
            ("a", "user", "a1"), ("b", "user", "b1"),
            ("a", "assistant", "a2"), ("a", "user", "a3"),
        ]:
            await db.execute(
                "INSERT INTO conversations (session_id, role, content) VALUES (?, ?, ?)",
                (sid, role, content),
            )
        await db.execute("INSERT INTO sessions (id) VALUES ('a'), ('b')")
        await db.commit()

    await memory.init_db()

    async with aiosqlite.connect(tmp_path / "old.db") as db:
        async with db.execute(
            "SELECT content, parent_id FROM conversations ORDER BY id"
        ) as cursor:
            rows = await cursor.fetchall()
        async with db.execute(
            "SELECT id, active_leaf_id FROM sessions WHERE id IN ('a', 'b')"
        ) as cursor:
            leaves = dict(await cursor.fetchall())
    # ids 1..4 = a1, b1, a2, a3 — parents chain within each session only.
    assert rows == [("a1", None), ("b1", None), ("a2", 1), ("a3", 3)]
    assert leaves == {"a": 4, "b": 2}


async def test_migration_is_idempotent(isolated_db):
    await memory.save_message("s1", "user", "hi")
    await memory.init_db()  # every startup re-runs it
    assert await memory.get_history("s1") == [{"role": "user", "content": "hi"}]


# --- lineage primitives ---------------------------------------------------------


async def test_save_message_chains_onto_active_leaf(isolated_db):
    first = await memory.save_message("s1", "user", "hello")
    second = await memory.save_message("s1", "assistant", "hi there")
    m1, m2 = await memory.get_message(first), await memory.get_message(second)
    assert m1["parent_id"] is None
    assert m2["parent_id"] == first


async def test_save_message_with_explicit_parent_forks(isolated_db):
    u1 = await memory.save_message("s1", "user", "hello")
    await memory.save_message("s1", "assistant", "reply one")
    # Edit-and-resend: sibling of u1 under the same (root) parent.
    u2 = await memory.save_message("s1", "user", "hello edited", parent_id=None)
    assert (await memory.get_message(u2))["parent_id"] is None
    # The fork is now the active path — the original branch is off-transcript.
    assert await memory.get_history("s1") == [{"role": "user", "content": "hello edited"}]
    # And the original is intact, reachable by switching back.
    await memory.set_active_leaf("s1", await memory.resolve_branch_leaf(u1))
    assert [m["content"] for m in await memory.get_history("s1")] == ["hello", "reply one"]


async def test_get_history_follows_only_the_active_path(isolated_db):
    u1 = await memory.save_message("s1", "user", "q1")
    await memory.save_message("s1", "assistant", "a1")
    await memory.save_message("s1", "user", "q2")
    await memory.save_message("s1", "assistant", "a2")
    # Retry a1: anchor at u1 and regenerate.
    await memory.set_active_leaf("s1", u1)
    await memory.save_message("s1", "assistant", "a1 retried")
    assert [m["content"] for m in await memory.get_history("s1")] == ["q1", "a1 retried"]


async def test_get_history_with_times_reports_siblings(isolated_db):
    u1 = await memory.save_message("s1", "user", "q1")
    a1 = await memory.save_message("s1", "assistant", "a1")
    await memory.set_active_leaf("s1", u1)
    a2 = await memory.save_message("s1", "assistant", "a1 retried")

    messages = await memory.get_history_with_times("s1")
    assert [m["content"] for m in messages] == ["q1", "a1 retried"]
    assert messages[0]["siblings"] == [u1]          # only root message
    assert messages[1]["siblings"] == [a1, a2]      # both replies, id order
    assert messages[1]["id"] == a2


async def test_tools_used_round_trips_through_history(isolated_db):
    """Tool-call visibility — a reply saved with tools_used comes back out of
    get_history_with_times as that list; a plain reply comes back as []."""
    await memory.save_message("s1", "user", "q1")
    await memory.save_message("s1", "assistant", "a1", tools_used=["get_weather", "create_reminder"])
    await memory.save_message("s1", "user", "q2")
    await memory.save_message("s1", "assistant", "a2")

    messages = await memory.get_history_with_times("s1")
    assert messages[1]["tools_used"] == ["get_weather", "create_reminder"]
    assert messages[3]["tools_used"] == []


async def test_root_edits_are_siblings_within_one_session_only(isolated_db):
    u_other = await memory.save_message("other", "user", "unrelated root")
    u1 = await memory.save_message("s1", "user", "v1")
    u2 = await memory.save_message("s1", "user", "v2", parent_id=None)
    messages = await memory.get_history_with_times("s1")
    assert messages[0]["siblings"] == [u1, u2]
    assert u_other not in messages[0]["siblings"]


async def test_resolve_branch_leaf_descends_newest_children(isolated_db):
    u1 = await memory.save_message("s1", "user", "q1")
    await memory.save_message("s1", "assistant", "a1")
    u2 = await memory.save_message("s1", "user", "q2")
    a2 = await memory.save_message("s1", "assistant", "a2")
    assert await memory.resolve_branch_leaf(u1) == a2
    assert await memory.resolve_branch_leaf(u2) == a2
    assert await memory.resolve_branch_leaf(a2) == a2


async def test_history_falls_back_to_newest_message_without_session_row(isolated_db):
    # Pre-BA debug sessions: messages exist, no sessions row.
    await memory.save_message("stray", "user", "hi")
    async with aiosqlite.connect(isolated_db.db_path) as db:
        await db.execute("DELETE FROM sessions WHERE id = 'stray'")
        await db.commit()
    assert await memory.get_history("stray") == [{"role": "user", "content": "hi"}]


# --- agent turns -----------------------------------------------------------------


async def test_stream_retry_regenerates_as_sibling(fake_acompletion):
    fake_acompletion.responses.append(make_text_response("first answer"))
    await agent.chat("question", session_id="s1")
    history = await memory.get_history_with_times("s1")
    original_reply = history[-1]

    fake_acompletion.responses.append(make_text_response("second answer"))
    events = [e async for e in agent.stream_retry(history[0]["id"], "s1")]
    assert events[-1]["type"] == "done"

    history = await memory.get_history_with_times("s1")
    assert [m["content"] for m in history] == ["question", "second answer"]
    assert history[-1]["siblings"] == [original_reply["id"], history[-1]["id"]]
    # The regenerating call saw the same user turn as the original.
    assert fake_acompletion.calls[-1]["messages"][-1] == {"role": "user", "content": "question"}


async def test_stream_chat_with_parent_id_forks_the_conversation(fake_acompletion):
    fake_acompletion.responses.append(make_text_response("about A"))
    await agent.chat("tell me about A", session_id="s1")
    edited = (await memory.get_history_with_times("s1"))[0]

    fake_acompletion.responses.append(make_text_response("about B"))
    # Editing the root message: the fork parent is the (None) root.
    events = [e async for e in agent.stream_chat("tell me about B", "s1", parent_id=None)]
    assert events[-1]["type"] == "done"

    history = await memory.get_history_with_times("s1")
    assert [m["content"] for m in history] == ["tell me about B", "about B"]
    assert history[0]["siblings"] == [edited["id"], history[0]["id"]]
    # The edited turn's LLM context excludes the abandoned branch.
    sent = fake_acompletion.calls[-1]["messages"]
    assert all("about A" not in str(m.get("content")) for m in sent)


# --- endpoints -------------------------------------------------------------------


def _sse_events(resp) -> list[str]:
    return [line for line in resp.text.splitlines() if line.startswith("data:")]


def test_chat_history_includes_ids_and_siblings():
    asyncio.run(memory.save_message(main.DEFAULT_SESSION_ID, "user", "hello"))
    token = create_access_token(get_settings())
    with TestClient(main.app) as client:
        resp = client.get("/chat/history", headers={"Authorization": f"Bearer {token}"})
    msg = resp.json()["messages"][0]
    assert msg["id"] > 0
    assert msg["siblings"] == [msg["id"]]


def test_retry_endpoint_regenerates_from_assistant_message(fake_acompletion):
    fake_acompletion.responses.append(make_text_response("take one"))
    asyncio.run(agent.chat("question", session_id="main"))
    reply = asyncio.run(memory.get_history_with_times("main"))[-1]

    fake_acompletion.responses.append(make_text_response("take two"))
    token = create_access_token(get_settings())
    with TestClient(main.app) as client:
        resp = client.post(
            "/chat/retry", json={"message_id": reply["id"]},
            headers={"Authorization": f"Bearer {token}"},
        )
    assert resp.status_code == 200
    assert any('"type": "done"' in line for line in _sse_events(resp))
    history = asyncio.run(memory.get_history_with_times("main"))
    assert [m["content"] for m in history] == ["question", "take two"]
    assert len(history[-1]["siblings"]) == 2


def test_retry_endpoint_rejects_unknown_and_proactive_messages():
    # A proactive push (reminder delivery) has no user turn above it.
    proactive = asyncio.run(memory.save_message("main", "assistant", "Reminder: stand up"))
    token = create_access_token(get_settings())
    with TestClient(main.app) as client:
        headers = {"Authorization": f"Bearer {token}"}
        assert client.post("/chat/retry", json={"message_id": 999999}, headers=headers).status_code == 404
        assert client.post("/chat/retry", json={"message_id": proactive}, headers=headers).status_code == 400


def test_edit_endpoint_creates_sibling_and_new_reply(fake_acompletion):
    fake_acompletion.responses.append(make_text_response("original reply"))
    asyncio.run(agent.chat("original question", session_id="main"))
    user_msg = asyncio.run(memory.get_history_with_times("main"))[0]

    fake_acompletion.responses.append(make_text_response("edited reply"))
    token = create_access_token(get_settings())
    with TestClient(main.app) as client:
        resp = client.post(
            "/chat/edit", json={"message_id": user_msg["id"], "message": "edited question"},
            headers={"Authorization": f"Bearer {token}"},
        )
    assert resp.status_code == 200
    history = asyncio.run(memory.get_history_with_times("main"))
    assert [m["content"] for m in history] == ["edited question", "edited reply"]
    assert history[0]["siblings"] == [user_msg["id"], history[0]["id"]]


def test_edit_endpoint_rejects_assistant_and_empty(fake_acompletion):
    fake_acompletion.responses.append(make_text_response("a reply"))
    asyncio.run(agent.chat("q", session_id="main"))
    history = asyncio.run(memory.get_history_with_times("main"))
    token = create_access_token(get_settings())
    with TestClient(main.app) as client:
        headers = {"Authorization": f"Bearer {token}"}
        resp = client.post(
            "/chat/edit", json={"message_id": history[-1]["id"], "message": "x"}, headers=headers
        )
        assert resp.status_code == 400
        resp = client.post(
            "/chat/edit", json={"message_id": history[0]["id"], "message": "   "}, headers=headers
        )
        assert resp.status_code == 400


def test_branch_endpoint_switches_active_path(fake_acompletion):
    fake_acompletion.responses.append(make_text_response("first answer"))
    asyncio.run(agent.chat("question", session_id="main"))
    user_msg, first_reply = asyncio.run(memory.get_history_with_times("main"))

    fake_acompletion.responses.append(make_text_response("second answer"))
    asyncio.run(_drain(agent.stream_retry(user_msg["id"], "main")))
    assert [m["content"] for m in asyncio.run(memory.get_history("main"))] == [
        "question", "second answer",
    ]

    token = create_access_token(get_settings())
    with TestClient(main.app) as client:
        resp = client.post(
            "/chat/branch", json={"message_id": first_reply["id"]},
            headers={"Authorization": f"Bearer {token}"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["session_id"] == "main"
    assert [m["content"] for m in body["messages"]] == ["question", "first answer"]
    # And the switch persists for subsequent history reads.
    assert [m["content"] for m in asyncio.run(memory.get_history("main"))] == [
        "question", "first answer",
    ]


async def _drain(stream) -> list[dict]:
    return [e async for e in stream]
