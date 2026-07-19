"""Milestones BH/BI — workspace panels and interactive terminal socket.
Model-free; the shell executor is faked (the real one shells out to cmd)."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import agent
import main
import workspace
from auth import create_access_token
from config import get_settings


def _auth() -> dict:
    return {"Authorization": f"Bearer {create_access_token(get_settings())}"}


def _token() -> str:
    return create_access_token(get_settings())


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


@pytest.mark.parametrize(
    "path,headers",
    [
        ("/workspace/terminal", {}),
        ("/workspace/terminal?token=garbage", {}),
        ("/workspace/terminal?token=valid-placeholder", {"CF-Connecting-IP": "203.0.113.9"}),
    ],
)
def test_terminal_socket_rejects_missing_invalid_and_tunnel_auth(path, headers):
    if "valid-placeholder" in path:
        path = path.replace("valid-placeholder", _token())
    with TestClient(main.app) as client:
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect(path, headers=headers):
                pass
    assert exc.value.code == 1008


def test_terminal_socket_forwards_input_resize_and_kill(monkeypatch):
    class FakeSession:
        def __init__(self):
            self.attached = None
            self.inputs = []
            self.sizes = []
            self.closed = []

        async def attach(self, websocket):
            self.attached = websocket
            await websocket.send_text("scrollback")

        def detach(self, websocket):
            self.attached = None

        async def input(self, data):
            self.inputs.append(data)

        async def resize(self, cols, rows):
            self.sizes.append((cols, rows))

        async def close(self, reason):
            self.closed.append(reason)
            await self.attached.close(code=1000)

    session = FakeSession()

    async def fake_start(cols, rows):
        assert (cols, rows) == (80, 24)
        return session

    monkeypatch.setattr(workspace.terminal_manager, "get_or_start", fake_start)
    with TestClient(main.app) as client:
        with client.websocket_connect(f"/workspace/terminal?token={_token()}") as ws:
            assert ws.receive_text() == "scrollback"
            ws.send_json({"input": "echo hi\r"})
            ws.send_json({"resize": True, "cols": 120, "rows": 40})
            ws.send_json({"kill": True})
            with pytest.raises(WebSocketDisconnect) as exc:
                ws.receive_text()
            assert exc.value.code == 1000
    assert session.inputs == ["echo hi\r"]
    assert session.sizes == [(120, 40)]
    assert session.closed == ["killed by user"]


def test_manager_never_reattaches_closed_session(monkeypatch):
    """An interactive shell can ignore SIGTERM, so process.alive() may stay
    True after close(). A closed session must never be handed back — it eats
    input silently while still replaying scrollback."""
    import threading

    import terminal as terminal_mod

    class ImmortalProcess:
        def __init__(self):
            self._eof = threading.Event()

        def read(self):
            self._eof.wait(timeout=5)
            return ""

        def write(self, data):
            pass

        def resize(self, cols, rows):
            pass

        def alive(self):
            return True  # the shell shrugged off the terminate signal

        def terminate(self):
            self._eof.set()

    monkeypatch.setattr(terminal_mod, "_spawn", lambda cols, rows: ImmortalProcess())

    async def scenario():
        manager = terminal_mod.TerminalManager()
        first = await manager.get_or_start(80, 24)
        await first.close("idle timeout")
        second = await manager.get_or_start(80, 24)
        await second.close("test cleanup")
        return first, second

    first, second = asyncio.run(scenario())
    assert first.closed
    assert second is not first


def test_terminal_socket_honors_kill_switch(monkeypatch):
    settings = get_settings().model_copy(update={"terminal_enabled": False})
    monkeypatch.setattr(workspace, "get_settings", lambda: settings)
    with TestClient(main.app) as client:
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect(f"/workspace/terminal?token={_token()}"):
                pass
    assert exc.value.code == 1008


def test_shell_rejects_empty_command():
    with TestClient(main.app) as client:
        resp = client.post("/workspace/shell", json={"command": "   "}, headers=_auth())
    assert resp.status_code == 400


def test_browser_state_inactive_without_session():
    with TestClient(main.app) as client:
        resp = client.get("/workspace/browser", headers=_auth())
    assert resp.status_code == 200
    assert resp.json() == {"active": False}


# --- Milestone BN — user-driven browser actions ------------------------------


def test_browser_action_dispatches_and_returns_state(monkeypatch):
    import tools.browser_automation as ba

    seen = []

    async def fake_action(action):
        seen.append(action)
        return {"result": "ok", "state": {"active": True, "url": "https://example.com", "title": "E", "screenshot": ""}}

    monkeypatch.setattr(ba, "browser_user_action", fake_action)
    with TestClient(main.app) as client:
        resp = client.post(
            "/workspace/browser/action",
            json={"kind": "navigate", "url": "example.com"},
            headers=_auth(),
        )
    assert resp.status_code == 200
    assert resp.json()["state"]["url"] == "https://example.com"
    assert seen[0]["kind"] == "navigate" and seen[0]["url"] == "example.com"


def test_browser_action_blocked_over_tunnel(monkeypatch):
    import tools.browser_automation as ba

    async def fake_action(action):  # must never be reached
        raise AssertionError("browser action ran despite tunnel origin")

    monkeypatch.setattr(ba, "browser_user_action", fake_action)
    with TestClient(main.app) as client:
        resp = client.post(
            "/workspace/browser/action",
            json={"kind": "click", "x": 1, "y": 2},
            headers={**_auth(), "CF-Connecting-IP": "203.0.113.9"},
        )
    assert resp.status_code == 403


def test_browser_action_rejects_unknown_kind():
    with TestClient(main.app) as client:
        resp = client.post(
            "/workspace/browser/action", json={"kind": "detonate"}, headers=_auth()
        )
    assert resp.status_code == 400


def test_browser_action_sync_guards():
    """Model-free checks on the sync dispatcher itself: no session → calm
    result; unsupported key names are refused, not guessed."""
    import tools.browser_automation as ba

    assert ba._page_instance is None
    out = ba._browser_user_action_sync({"kind": "click", "x": 5, "y": 5})
    assert out["result"] == "No active browser session."
    assert out["state"] == {"active": False}
    assert "Unknown action" in ba._browser_user_action_sync({"kind": "wat"})["result"]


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
