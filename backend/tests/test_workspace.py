"""Milestone BH — workspace panel APIs: terminal, browser view, diff list.
Model-free; the shell executor is faked (the real one shells out to cmd)."""

import asyncio

import pytest
from fastapi.testclient import TestClient

import agent
import main
import workspace
from auth import create_access_token
from config import get_settings


def _auth() -> dict:
    return {"Authorization": f"Bearer {create_access_token(get_settings())}"}


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/workspace/diffs"),
        ("POST", "/workspace/shell"),
        ("GET", "/workspace/browser"),
    ],
)
def test_every_route_rejects_missing_token(method, path):
    with TestClient(main.app) as client:
        resp = client.request(method, path)
    assert resp.status_code == 401


def test_shell_runs_command_and_reports_cwd(monkeypatch):
    async def fake_run_shell(command):
        return f"ran: {command}"

    monkeypatch.setattr(workspace, "run_shell", fake_run_shell)
    with TestClient(main.app) as client:
        resp = client.post("/workspace/shell", json={"command": "echo hi"}, headers=_auth())
    assert resp.status_code == 200
    data = resp.json()
    assert data["output"] == "ran: echo hi"
    assert data["cwd"]


def test_shell_blocked_over_tunnel(monkeypatch):
    async def fake_run_shell(command):  # must never be reached
        raise AssertionError("shell ran despite tunnel origin")

    monkeypatch.setattr(workspace, "run_shell", fake_run_shell)
    with TestClient(main.app) as client:
        resp = client.post(
            "/workspace/shell",
            json={"command": "echo hi"},
            headers={**_auth(), "CF-Connecting-IP": "203.0.113.9"},
        )
    assert resp.status_code == 403


def test_shell_rejects_empty_command():
    with TestClient(main.app) as client:
        resp = client.post("/workspace/shell", json={"command": "   "}, headers=_auth())
    assert resp.status_code == 400


def test_browser_state_inactive_without_session():
    with TestClient(main.app) as client:
        resp = client.get("/workspace/browser", headers=_auth())
    assert resp.status_code == 200
    assert resp.json() == {"active": False}


def test_record_edit_renders_unified_diff_newest_first():
    workspace.reset()
    workspace.record_edit("/tmp/a.txt", None, "hello\n")
    workspace.record_edit("/tmp/a.txt", "hello\n", "hello\nworld\n")
    edits = workspace.edits()
    assert [e["path"] for e in edits] == ["/tmp/a.txt", "/tmp/a.txt"]
    assert edits[0]["created"] is False
    assert "+world" in edits[0]["diff"]
    assert edits[1]["created"] is True
    assert "/dev/null" in edits[1]["diff"]
    assert "+hello" in edits[1]["diff"]


def test_edit_ring_buffer_caps_length():
    workspace.reset()
    for i in range(workspace._MAX_EDITS + 5):
        workspace.record_edit(f"/tmp/f{i}", None, "x\n")
    edits = workspace.edits()
    assert len(edits) == workspace._MAX_EDITS
    # Newest first — the overflowed oldest entries are the ones dropped.
    assert edits[0]["path"] == f"/tmp/f{workspace._MAX_EDITS + 4}"


def test_run_tool_write_file_captures_before_and_after(tmp_path):
    workspace.reset()
    target = tmp_path / "note.md"

    result = asyncio.run(agent._run_tool("write_file", {"path": str(target), "content": "v1\n"}))
    assert "Wrote" in result
    result = asyncio.run(agent._run_tool("write_file", {"path": str(target), "content": "v2\n"}))
    assert "Wrote" in result

    edits = workspace.edits()
    assert len(edits) == 2
    assert edits[0]["created"] is False   # newest first: the v1→v2 rewrite
    assert "-v1" in edits[0]["diff"] and "+v2" in edits[0]["diff"]
    assert edits[1]["created"] is True


def test_failed_write_records_nothing(tmp_path):
    workspace.reset()
    bad_path = str(tmp_path / "no-such-dir" / "x.txt")
    result = asyncio.run(agent._run_tool("write_file", {"path": bad_path, "content": "x"}))
    assert result.startswith("Error")
    assert workspace.edits() == []
