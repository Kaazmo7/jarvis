"""Milestone AV — /memory viewer/editor API. Model-free; seeds via memory
functions and exercises the routes over TestClient (same JWT caveat as
test_main.py: token creation and the auth dependency both read the real .env)."""

import asyncio

import pytest
from fastapi.testclient import TestClient

import main
import memory
from auth import create_access_token
from config import get_settings


def _auth() -> dict:
    return {"Authorization": f"Bearer {create_access_token(get_settings())}"}


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/memory"),
        ("PUT", "/memory/facts"),
        ("DELETE", "/memory/facts?key=x"),
        ("PUT", "/memory/summary"),
        ("GET", "/memory/note?title=x"),
        ("PUT", "/memory/notes"),
        ("DELETE", "/memory/notes?title=x"),
        ("GET", "/memory/contact?name=x"),
        ("PUT", "/memory/contacts"),
        ("DELETE", "/memory/contacts?name=x"),
    ],
)
def test_every_route_rejects_missing_token(method, path):
    with TestClient(main.app) as client:
        resp = client.request(method, path)
    assert resp.status_code == 401


def test_overview_returns_all_four_kinds():
    asyncio.run(memory.save_fact("favorite color", "blue"))
    asyncio.run(memory.save_summary("main", "We talked about colors.", 3))
    asyncio.run(memory.create_note("packing list", "socks"))
    asyncio.run(memory.create_contact("Mom", relationship="mother"))

    with TestClient(main.app) as client:
        resp = client.get("/memory", headers=_auth())
    assert resp.status_code == 200
    data = resp.json()
    assert data["facts"] == {"favorite color": "blue"}
    assert data["summary"] == "We talked about colors."
    assert [n["title"] for n in data["notes"]] == ["packing list"]
    assert [(c["name"], c["relationship"]) for c in data["contacts"]] == [("Mom", "mother")]


def test_fact_put_upserts_and_delete_removes():
    with TestClient(main.app) as client:
        assert client.put("/memory/facts", json={"key": "city", "value": "Oslo"}, headers=_auth()).status_code == 200
        assert client.put("/memory/facts", json={"key": "city", "value": "Bergen"}, headers=_auth()).status_code == 200
        assert asyncio.run(memory.get_facts()) == {"city": "Bergen"}
        assert client.delete("/memory/facts?key=city", headers=_auth()).status_code == 200
        assert asyncio.run(memory.get_facts()) == {}


def test_summary_put_rewrites_content_but_preserves_cursor():
    asyncio.run(memory.save_summary("main", "old summary", 42))
    with TestClient(main.app) as client:
        resp = client.put("/memory/summary", json={"content": "corrected summary"}, headers=_auth())
    assert resp.status_code == 200
    assert asyncio.run(memory.get_summary("main")) == "corrected summary"
    assert asyncio.run(memory.get_summary_cursor("main")) == 42


def test_note_edit_read_delete_round_trip():
    asyncio.run(memory.create_note("plan", "v1"))
    with TestClient(main.app) as client:
        assert client.put("/memory/notes", json={"title": "plan", "body": "v2"}, headers=_auth()).status_code == 200
        resp = client.get("/memory/note?title=plan", headers=_auth())
        assert resp.status_code == 200
        assert resp.json() == {"title": "plan", "body": "v2"}
        assert client.get("/memory/note?title=missing", headers=_auth()).status_code == 404
        assert client.delete("/memory/notes?title=plan", headers=_auth()).status_code == 200
        assert client.delete("/memory/notes?title=plan", headers=_auth()).status_code == 404


def test_contact_update_and_delete():
    asyncio.run(memory.create_contact("Ann", email="old@x.com"))
    body = {"name": "Ann", "email": "new@x.com", "phone": "555", "relationship": "friend", "notes": ""}
    with TestClient(main.app) as client:
        assert client.put("/memory/contacts", json=body, headers=_auth()).status_code == 200
        contact = asyncio.run(memory.get_contact("Ann"))
        assert (contact["email"], contact["phone"], contact["relationship"]) == ("new@x.com", "555", "friend")
        assert client.put("/memory/contacts", json={**body, "name": "Nobody"}, headers=_auth()).status_code == 404
        assert client.delete("/memory/contacts?name=Ann", headers=_auth()).status_code == 200
        assert client.delete("/memory/contacts?name=Ann", headers=_auth()).status_code == 404
