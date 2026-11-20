"""Milestone BH — workspace panel APIs: the terminal drawer, the read-only
browser view, and the session diff list.

State is process-local and deliberately unpersisted: the diff list answers
"what did Jarvis change on disk *this session*", so a restart clearing it is
correct, not a bug (the durable record is the audit log).
"""

import asyncio
import difflib
import os
import time
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

import memory
from auth import get_current_user, verify_token
from config import get_settings
from ratelimit import came_via_tunnel
from terminal import TerminalUnavailable, manager as terminal_manager
from tools.computer import run_shell

router = APIRouter(prefix="/workspace", tags=["workspace"])

# --- File-edit capture (diff panel) ----------------------------------------

_MAX_EDITS = 100        # session ring buffer — oldest edits fall off
_MAX_DIFF_CHARS = 20000  # per-edit payload cap; the frontend scrolls, this is
                         # only against a pathological multi-MB rewrite

# Each entry: {path, before (None = file didn't exist), after, ts}
_EDITS: list[dict] = []


def reset() -> None:
    """Fresh state for a new app instance (tests spin up many)."""
    _EDITS.clear()


async def shutdown_terminal() -> None:
    await terminal_manager.shutdown()


def _read_before(path: str) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None  # new file (or unreadable — either way there's no "before")


async def snapshot_before(path: str) -> str | None:
    """Capture a file's pre-write content. Called by agent._run_tool
    immediately before dispatching write_file."""
    return await asyncio.to_thread(_read_before, path)


def record_edit(path: str, before: str | None, after: str) -> None:
    """Record a completed write_file. Only called after the write succeeded —
    a raised write never reaches here, so the list can't claim phantom edits."""
    _EDITS.append({"path": path, "before": before, "after": after, "ts": time.time()})
    del _EDITS[:-_MAX_EDITS]


def _unified(before: str | None, after: str, path: str) -> str:
    diff = "".join(
        difflib.unified_diff(
            (before or "").splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile=f"a/{path}" if before is not None else "/dev/null",
            tofile=f"b/{path}",
        )
    )
    if len(diff) > _MAX_DIFF_CHARS:
        diff = diff[:_MAX_DIFF_CHARS] + f"\n… truncated ({len(diff)} chars total)"
    return diff


def edits() -> list[dict]:
    """Newest-first edit list with rendered unified diffs."""
    return [
        {
            "path": e["path"],
            "ts": e["ts"],
            "created": e["before"] is None,
            "diff": _unified(e["before"], e["after"], e["path"]),
        }
        for e in reversed(_EDITS)
    ]


# --- Routes -----------------------------------------------------------------


@router.get("/diffs")
async def workspace_diffs(username: Annotated[str, Depends(get_current_user)]):
    return {"edits": edits()}


class ShellRequest(BaseModel):
    command: str


@router.post("/shell")
async def workspace_shell(
    body: ShellRequest,
    request: Request,
    username: Annotated[str, Depends(get_current_user)],
):
    """Run one user-typed command through the same executor as the run_shell
    tool (same timeout, same minimal env). The user typing the command IS the
    approval — but remote origins get nothing, mirroring _REMOTE_BLOCKED:
    a stolen token over the tunnel must not become a shell."""
    if came_via_tunnel(request.headers):
        raise HTTPException(
            status_code=403, detail="The terminal is not available over a remote connection."
        )
    command = body.command.strip()
    if not command:
        raise HTTPException(status_code=400, detail="Empty command.")
    # Same persisted trail as agent-run shell commands, distinct origin.
    await memory.log_tool_call("run_shell", "terminal", f"Run shell command: {command}")
    try:
        output = await run_shell(command)
    except Exception as e:
        # Same fail-soft as agent._run_tool — a bad command is terminal
        # output, not a 500.
        output = f"Error: {e}"
    return {"output": output, "cwd": os.getcwd()}


@router.get("/browser")
async def workspace_browser(username: Annotated[str, Depends(get_current_user)]):
    from tools.browser_automation import browser_state  # lazy, like _run_tool's TOOLS import

    return await browser_state()


class BrowserActionRequest(BaseModel):
    kind: str
    url: str | None = None
    x: float | None = None
    y: float | None = None
    text: str | None = None
    key: str | None = None
    dy: float | None = None


_BROWSER_ACTION_KINDS = {"navigate", "click", "type", "press", "scroll", "back", "reload"}


@router.post("/browser/action")
async def workspace_browser_action(
    body: BrowserActionRequest,
    request: Request,
    username: Annotated[str, Depends(get_current_user)],
):
    """Milestone BN — the user drives the agent's browser from the panel.
    The user acting IS the approval (same doctrine as the terminal), and the
    same remote rule applies: a stolen token over the tunnel must not become
    a hand on the local browser."""
    if came_via_tunnel(request.headers):
        raise HTTPException(
            status_code=403, detail="Browser control is not available over a remote connection."
        )
    if body.kind not in _BROWSER_ACTION_KINDS:
        raise HTTPException(status_code=400, detail=f"Unknown action: {body.kind}")
    # Log navigations to the audit trail like tool-driven browsing; keystrokes
    # and clicks are deliberately not logged (content may be sensitive, and
    # per-keypress rows would flood the log).
    if body.kind in ("navigate", "back", "reload"):
        detail = f"Browser panel: {body.kind}" + (f" to {body.url}" if body.url else "")
        await memory.log_tool_call("browser_user", "browser_panel", detail)
    from tools.browser_automation import browser_user_action

    return await browser_user_action(body.model_dump())


@router.websocket("/terminal")
async def workspace_terminal(websocket: WebSocket):
    """Local-only interactive PTY. Browser WebSockets cannot set an auth
    header, so this follows /device's signed ``?token=`` handshake pattern."""
    settings = get_settings()
    token = websocket.query_params.get("token")
    if (
        not settings.terminal_enabled
        or came_via_tunnel(websocket.headers)
        or not token
    ):
        await websocket.close(code=1008)
        return
    try:
        verify_token(token, settings)
    except HTTPException:
        await websocket.close(code=1008)
        return

    try:
        session = await terminal_manager.get_or_start(cols=80, rows=24)
    except TerminalUnavailable:
        await websocket.close(code=1011)
        return
    await websocket.accept()
    await session.attach(websocket)
    try:
        while True:
            message = await websocket.receive_json()
            if isinstance(message.get("input"), str):
                await session.input(message["input"])
            elif message.get("resize"):
                try:
                    cols = max(2, min(int(message.get("cols", 80)), 500))
                    rows = max(1, min(int(message.get("rows", 24)), 200))
                except (TypeError, ValueError):
                    await websocket.close(code=1003)
                    return
                await session.resize(cols, rows)
            elif message.get("kill"):
                await session.close("killed by user")
                return
    except WebSocketDisconnect:
        pass
    finally:
        # A drawer close only detaches. The process and scrollback deliberately
        # remain alive for the next authenticated local attachment. This is
        # also safe after kill, whose close() already cleared the socket.
        session.detach(websocket)
