"""Exercise the actual Desk API routes without touching Downloads or Spotify."""

from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

import pytest

from auth import get_current_user
import media_api
import organizer_api


@pytest.fixture
def downloads(tmp_path):
    folder = tmp_path / "Downloads"
    folder.mkdir()
    return folder


@pytest.fixture
def client(downloads, monkeypatch):
    monkeypatch.setattr(organizer_api, "_DOWNLOADS", downloads)
    app = FastAPI()
    app.dependency_overrides[get_current_user] = lambda: "test"
    app.include_router(media_api.router)
    app.include_router(organizer_api.router)
    with TestClient(app) as client:
        yield client


def test_playlist_uses_playlist_handler_and_returns_spotify_feedback(client, monkeypatch):
    playback = AsyncMock(return_value="No active Spotify device.")
    monkeypatch.setattr(media_api.spotify, "spotify_play_playlist", playback)
    response = client.post("/media/playlist", params={"uri": "spotify:playlist:example"})

    assert response.status_code == 200
    assert response.json() == {"result": "No active Spotify device."}
    playback.assert_awaited_once_with("spotify:playlist:example")
    assert client.post("/media/missing").status_code == 404


def test_organizer_keeps_both_existing_files_and_reports_partial_moves(client, downloads):
    source = downloads / "report.txt"
    source.write_text("new report", encoding="utf-8")
    target_dir = downloads / "Jarvis Organized" / "Documents"
    target_dir.mkdir(parents=True)
    original = target_dir / source.name
    original.write_text("existing report", encoding="utf-8")
    collision = target_dir / f"report-{source.stat().st_mtime_ns}.txt"
    collision.write_text("existing archive", encoding="utf-8")
    (downloads / "move.txt").write_text("movable", encoding="utf-8")

    response = client.post("/organizer/apply", json={"names": ["report.txt", "missing.txt", "move.txt"]})

    assert response.status_code == 200
    assert [entry["name"] for entry in response.json()["failed"]] == ["report.txt", "missing.txt"]
    assert len(response.json()["moved"]) == 1
    assert (target_dir / "move.txt").read_text(encoding="utf-8") == "movable"
    assert source.read_text(encoding="utf-8") == "new report"
    assert original.read_text(encoding="utf-8") == "existing report"
    assert collision.read_text(encoding="utf-8") == "existing archive"


def test_organizer_renames_when_only_the_original_name_is_taken(client, downloads):
    source = downloads / "report.txt"
    source.write_text("new report", encoding="utf-8")
    stamp = source.stat().st_mtime_ns
    target_dir = downloads / "Jarvis Organized" / "Documents"
    target_dir.mkdir(parents=True)
    original = target_dir / source.name
    original.write_text("existing report", encoding="utf-8")

    response = client.post("/organizer/apply", json={"names": [source.name]})

    assert response.status_code == 200
    assert response.json()["failed"] == []
    assert not source.exists()
    assert original.read_text(encoding="utf-8") == "existing report"
    assert (target_dir / f"report-{stamp}.txt").read_text(encoding="utf-8") == "new report"


def test_organizer_leaves_changed_or_unreviewed_files_in_downloads(client, downloads):
    source = downloads / "report.txt"
    source.write_text("first draft", encoding="utf-8")
    preview = client.get("/organizer/plan").json()["files"]
    assert [entry["name"] for entry in preview] == ["report.txt"]
    versions = {entry["name"]: entry["version"] for entry in preview}
    source.write_text("different draft", encoding="utf-8")
    unreviewed = downloads / "other.txt"
    unreviewed.touch()

    response = client.post("/organizer/apply", json={"names": [source.name, unreviewed.name], "versions": versions})

    assert response.status_code == 200
    assert response.json()["moved"] == []
    failures = {entry["name"]: entry["reason"] for entry in response.json()["failed"]}
    assert "changed since review" in failures[source.name]
    assert "reviewed list" in failures[unreviewed.name]
    assert source.read_text(encoding="utf-8") == "different draft"
    assert unreviewed.is_file()
