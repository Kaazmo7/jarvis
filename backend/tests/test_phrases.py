"""Custom zero-LLM phrases — memory.py CRUD + the /phrases API + the
quick_commands.py matcher that ties them together. isolated_db (autouse in
conftest) gives every test a fresh custom_phrases table.
"""
import aiosqlite
import pytest
from fastapi.testclient import TestClient

import main
import memory
import quick_commands
from auth import create_access_token
from config import get_settings


def _auth():
    return {"Authorization": f"Bearer {create_access_token(get_settings())}"}


# --- memory.py CRUD ------------------------------------------------------------


async def test_create_and_find_normalizes_case_and_punctuation():
    await memory.create_custom_phrase("Daddy's home!", "on", "govee")
    row = await memory.find_custom_phrase("  daddy's home  ")
    assert row is not None
    assert row["action"] == "on"
    assert row["device_filter"] == "govee"


async def test_find_no_match_returns_none():
    assert await memory.find_custom_phrase("nothing registered") is None


async def test_duplicate_normalized_phrase_raises_integrity_error():
    await memory.create_custom_phrase("movie time", "off")
    with pytest.raises(aiosqlite.IntegrityError):
        await memory.create_custom_phrase("Movie Time", "off")


async def test_list_returns_all_phrases():
    await memory.create_custom_phrase("good night", "off")
    await memory.create_custom_phrase("good morning", "on")
    rows = await memory.list_custom_phrases()
    assert {r["phrase"] for r in rows} == {"good night", "good morning"}


async def test_delete_removes_the_row():
    phrase_id = await memory.create_custom_phrase("leaving now", "off")
    assert await memory.delete_custom_phrase(phrase_id) is True
    assert await memory.find_custom_phrase("leaving now") is None


async def test_delete_unknown_id_returns_false():
    assert await memory.delete_custom_phrase(999) is False


# --- quick_commands.py matcher --------------------------------------------


async def test_quick_commands_runs_a_registered_phrase(monkeypatch):
    await memory.create_custom_phrase("daddy's home", "on", "govee")
    calls = []

    async def fake_find_and_control(name, action):
        calls.append((name, action))
        return "Govee lights on."

    monkeypatch.setattr(quick_commands.ha_tool, "find_and_control", fake_find_and_control)
    result = await quick_commands.match_and_run("daddy's home")
    assert result is not None
    assert result.tool_name == "control_device"
    assert calls == [("govee", "on")]


async def test_quick_commands_empty_device_filter_means_all():
    await memory.create_custom_phrase("movie time", "off")
    row = await memory.find_custom_phrase("movie time")
    assert row["device_filter"] == ""


async def test_scene_runs_lights_and_spotify_and_tolerates_please(monkeypatch):
    await memory.create_custom_phrase("gaming mode", "on", "desk", "gaming focus")
    lights, music = [], []

    async def fake_lights(name, action):
        lights.append((name, action))
        return "Desk lights on."

    async def fake_spotify(query):
        music.append(query)
        return "Playing gaming focus."

    monkeypatch.setattr(quick_commands.ha_tool, "find_and_control", fake_lights)
    monkeypatch.setattr(quick_commands.spotify_tool, "spotify_play", fake_spotify)
    result = await quick_commands.match_and_run("Gaming mode please!")

    assert lights == [("desk", "on")]
    assert music == ["gaming focus"]
    assert result is not None
    assert result.tool_name == "control_device"


async def test_gaming_room_alias_runs_registered_gaming_mode(monkeypatch):
    await memory.create_custom_phrase("gaming mode", "on", "desk")
    calls = []

    async def fake_find_and_control(name, action):
        calls.append((name, action))
        return "Desk is on."

    monkeypatch.setattr(quick_commands.ha_tool, "find_and_control", fake_find_and_control)
    result = await quick_commands.match_and_run("Jarvis change to gaming room")

    # The wake word is stripped by local_voice before quick commands run; chat
    # callers can use the natural scene wording directly.
    assert result is None
    result = await quick_commands.match_and_run("change to gaming room")
    assert calls == [("desk", "on")]
    assert result is not None
    assert result.additional_tools == ()


async def test_voice_help_lists_configured_scenes_without_an_llm():
    await memory.create_custom_phrase("gaming mode", "on", "desk")
    result = await quick_commands.match_and_run("What can I say?")
    assert result is not None
    assert result.tool_name == "voice_help"
    assert "gaming mode" in result.reply
    assert "open Steam" in result.reply


# --- /phrases API ----------------------------------------------------------


def test_create_list_delete_round_trip():
    with TestClient(main.app) as client:
        resp = client.post(
            "/phrases",
            json={"phrase": "daddy's home", "action": "on", "device_filter": "govee"},
            headers=_auth(),
        )
        assert resp.status_code == 200
        phrase_id = resp.json()["id"]

        listed = client.get("/phrases", headers=_auth()).json()
        assert len(listed) == 1
        assert listed[0]["phrase"] == "daddy's home"
        assert listed[0]["action"] == "on"
        assert listed[0]["spotify_query"] == ""

        deleted = client.delete(f"/phrases/{phrase_id}", headers=_auth())
        assert deleted.status_code == 200
        assert client.get("/phrases", headers=_auth()).json() == []


def test_create_rejects_invalid_action():
    with TestClient(main.app) as client:
        resp = client.post(
            "/phrases", json={"phrase": "test", "action": "explode"}, headers=_auth()
        )
        assert resp.status_code == 400


def test_create_rejects_empty_scene():
    with TestClient(main.app) as client:
        resp = client.post(
            "/phrases", json={"phrase": "nothing", "action": "none"}, headers=_auth()
        )
        assert resp.status_code == 400


def test_create_rejects_empty_phrase():
    with TestClient(main.app) as client:
        resp = client.post("/phrases", json={"phrase": "  ", "action": "on"}, headers=_auth())
        assert resp.status_code == 400


def test_create_duplicate_phrase_returns_409():
    with TestClient(main.app) as client:
        client.post("/phrases", json={"phrase": "good night", "action": "off"}, headers=_auth())
        resp = client.post("/phrases", json={"phrase": "Good Night", "action": "off"}, headers=_auth())
        assert resp.status_code == 409


def test_delete_unknown_phrase_returns_404():
    with TestClient(main.app) as client:
        resp = client.delete("/phrases/999", headers=_auth())
        assert resp.status_code == 404


def test_phrases_routes_require_auth():
    with TestClient(main.app) as client:
        assert client.get("/phrases").status_code == 401
        assert client.post("/phrases", json={"phrase": "x", "action": "on"}).status_code == 401
