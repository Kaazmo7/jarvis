"""Milestone BI — one persistent, local interactive terminal session.

The terminal is intentionally process-local. Closing the drawer only detaches
its WebSocket; the PTY and bounded scrollback survive until the user kills it,
the shell exits, the idle timeout fires, or Jarvis shuts down.
"""

import asyncio
import errno
import os
import signal
import struct
import subprocess
import sys
import time
from collections import deque
from typing import Any, Awaitable, Callable

import memory

_MAX_SCROLLBACK_CHARS = 100_000
_IDLE_TIMEOUT_SECONDS = 30 * 60


class TerminalUnavailable(RuntimeError):
    pass


def _terminal_env() -> dict[str, str]:
    """Keep the user's complete environment, adding only capability hints
    that a browser-backed xterm can truthfully support."""
    env = os.environ.copy()
    env.update({"TERM": "xterm-256color", "COLORTERM": "truecolor"})
    env.setdefault("CLICOLOR", "1")  # macOS/BSD ls color output
    return env


class _PosixProcess:
    def __init__(self, cols: int, rows: int):
        import fcntl
        import pty
        import termios

        master, slave = pty.openpty()
        shell = os.environ.get("SHELL") or "/bin/sh"
        argv = [shell, "-i"]
        self._master = master
        self._fcntl = fcntl
        self._termios = termios
        self.resize(cols, rows)
        try:
            self.process = subprocess.Popen(
                argv,
                stdin=slave,
                stdout=slave,
                stderr=slave,
                cwd=os.getcwd(),
                env=_terminal_env(),
                start_new_session=True,
                close_fds=True,
            )
        finally:
            os.close(slave)

    def read(self) -> str:
        try:
            return os.read(self._master, 4096).decode("utf-8", errors="replace")
        except OSError as exc:
            # Linux reports EIO when the slave side closes; macOS commonly
            # returns an empty read. Both mean normal shell termination.
            if exc.errno == errno.EIO:
                return ""
            raise

    def write(self, data: str) -> None:
        os.write(self._master, data.encode("utf-8"))

    def resize(self, cols: int, rows: int) -> None:
        self._fcntl.ioctl(
            self._master,
            self._termios.TIOCSWINSZ,
            struct.pack("HHHH", rows, cols, 0, 0),
        )

    def alive(self) -> bool:
        return self.process.poll() is None

    def terminate(self) -> None:
        # SIGHUP first — the "terminal went away" signal interactive shells
        # honor. zsh/bash ignore SIGTERM at an interactive prompt, and the
        # slave never became their controlling tty (start_new_session), so
        # closing the master alone hangs up nothing. Escalate to SIGKILL if
        # the shell is still around after a short grace.
        for sig in (signal.SIGHUP, signal.SIGKILL):
            if not self.alive():
                break
            try:
                os.killpg(self.process.pid, sig)
            except ProcessLookupError:
                break
            try:
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                pass
        try:
            os.close(self._master)
        except OSError:
            pass


class _WindowsProcess:
    def __init__(self, cols: int, rows: int):
        try:
            from winpty import PtyProcess
        except ImportError as exc:  # optional off Windows; fallback stays live
            raise TerminalUnavailable("ConPTY support is not installed") from exc

        shell = os.environ.get("COMSPEC") or "cmd.exe"
        self.process = PtyProcess.spawn(
            [shell], cwd=os.getcwd(), env=_terminal_env(), dimensions=(rows, cols)
        )

    def read(self) -> str:
        try:
            return self.process.read(4096)
        except EOFError:
            return ""

    def write(self, data: str) -> None:
        self.process.write(data)

    def resize(self, cols: int, rows: int) -> None:
        self.process.setwinsize(rows, cols)

    def alive(self) -> bool:
        return self.process.isalive()

    def terminate(self) -> None:
        # close(force=True) releases the ConPTY/socket handles as well as
        # terminating a still-live child; terminate() alone leaves them open.
        self.process.close(force=True)


def _spawn(cols: int, rows: int):
    if os.name == "nt":
        return _WindowsProcess(cols, rows)
    if os.name == "posix":
        return _PosixProcess(cols, rows)
    raise TerminalUnavailable(f"Interactive terminals are unsupported on {sys.platform}")


class TerminalSession:
    def __init__(
        self,
        process: Any,
        on_exit: Callable[["TerminalSession"], Awaitable[None]],
    ):
        self.process = process
        self.started_at = time.monotonic()
        self.last_activity = self.started_at
        self._on_exit = on_exit
        self._socket = None
        self._scrollback: deque[str] = deque()
        self._scrollback_chars = 0
        self._send_lock = asyncio.Lock()
        self.closed = False
        self._reader = asyncio.create_task(self._read_loop())
        self._idle = asyncio.create_task(self._idle_loop())

    def _remember(self, chunk: str) -> None:
        self._scrollback.append(chunk)
        self._scrollback_chars += len(chunk)
        while self._scrollback_chars > _MAX_SCROLLBACK_CHARS and self._scrollback:
            removed = self._scrollback.popleft()
            self._scrollback_chars -= len(removed)

    async def attach(self, websocket) -> None:
        async with self._send_lock:
            old = self._socket
            self._socket = websocket
            self.last_activity = time.monotonic()
            if old is not None and old is not websocket:
                try:
                    await old.close(code=1012)
                except Exception:
                    pass
            replay = "".join(self._scrollback)
            if replay:
                await websocket.send_text(replay)

    def detach(self, websocket) -> None:
        if self._socket is websocket:
            self._socket = None

    async def input(self, data: str) -> None:
        if self.closed:
            return
        self.last_activity = time.monotonic()
        await asyncio.to_thread(self.process.write, data)

    async def resize(self, cols: int, rows: int) -> None:
        if self.closed:
            return
        await asyncio.to_thread(self.process.resize, cols, rows)

    async def _read_loop(self) -> None:
        try:
            while not self.closed:
                chunk = await asyncio.to_thread(self.process.read)
                if not chunk:
                    break
                self._remember(chunk)
                async with self._send_lock:
                    websocket = self._socket
                    if websocket is not None:
                        try:
                            await websocket.send_text(chunk)
                        except Exception:
                            self.detach(websocket)
        finally:
            await self.close("shell exited")

    async def _idle_loop(self) -> None:
        try:
            while not self.closed:
                remaining = _IDLE_TIMEOUT_SECONDS - (time.monotonic() - self.last_activity)
                if remaining <= 0:
                    await self.close("idle timeout")
                    return
                await asyncio.sleep(min(remaining, 30))
        except asyncio.CancelledError:
            pass

    async def close(self, reason: str) -> None:
        if self.closed:
            return
        self.closed = True
        # terminate() also closes the PTY handle when the child has already
        # exited, so natural exits do not leak a master fd/ConPTY handle.
        await asyncio.to_thread(self.process.terminate)
        for task in (self._reader, self._idle):
            if task is not asyncio.current_task() and not task.done():
                task.cancel()
        # Release the manager slot before touching the socket — a hung peer
        # must never leave a closed session registered as reattachable.
        await self._on_exit(self)
        duration = max(0.0, time.monotonic() - self.started_at)
        await memory.log_tool_call(
            "terminal_session",
            "terminal",
            f"Closed interactive terminal after {duration:.1f}s ({reason})",
        )
        websocket, self._socket = self._socket, None
        if websocket is not None:
            try:
                await asyncio.wait_for(websocket.close(code=1000), timeout=3)
            except Exception:
                pass


class TerminalManager:
    def __init__(self):
        self._session: TerminalSession | None = None
        self._lock = asyncio.Lock()

    async def get_or_start(self, cols: int, rows: int) -> TerminalSession:
        async with self._lock:
            if (
                self._session is not None
                and not self._session.closed
                and self._session.process.alive()
            ):
                return self._session
            process = await asyncio.to_thread(_spawn, cols, rows)
            session = TerminalSession(process, self._exited)
            self._session = session
            await memory.log_tool_call(
                "terminal_session", "terminal", "Opened interactive terminal"
            )
            return session

    async def _exited(self, session: TerminalSession) -> None:
        async with self._lock:
            if self._session is session:
                self._session = None

    async def shutdown(self, reason: str = "backend shutdown") -> None:
        async with self._lock:
            session = self._session
        if session is not None:
            await session.close(reason)


manager = TerminalManager()
