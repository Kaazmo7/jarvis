"""Milestone AT — supervisor decision logic.

Model-free and process-free: the subprocess spawn and the HTTP health poll are
mocked, and time.sleep is a no-op, so the whole file runs in milliseconds and
never touches a real backend (or the one this machine may have running).
"""
import json

import pytest

import supervisor


@pytest.fixture(autouse=True)
def _reset_shutdown():
    supervisor._shutdown = False
    yield
    supervisor._shutdown = False


class FakeProc:
    def __init__(self, exit_code=None):
        self._code = exit_code
        self.pid = 4321

    def poll(self):
        return self._code

    @property
    def returncode(self):
        return self._code


def _no_sleep(monkeypatch):
    monkeypatch.setattr(supervisor.time, "sleep", lambda *_: None)


def _health_seq(monkeypatch, results):
    """Feed _http_get a fixed sequence of (ok, body) for the health checks."""
    it = iter(results)
    monkeypatch.setattr(supervisor, "_http_get", lambda *a, **k: next(it))
    monkeypatch.setattr(supervisor, "_health_url", lambda: "http://x/health")


def _clock(monkeypatch, values):
    # Clamp to the last value once exhausted — supervisor.time is the *global*
    # time module, and pytest-asyncio's teardown calls monotonic() too; a bare
    # iterator would StopIteration there.
    state = {"i": 0}

    def _next():
        v = values[min(state["i"], len(values) - 1)]
        state["i"] += 1
        return v

    monkeypatch.setattr(supervisor.time, "monotonic", _next)


# --- the core watch state machine -------------------------------------------

def test_restarts_when_backend_exits(monkeypatch):
    _no_sleep(monkeypatch)
    _health_seq(monkeypatch, [(True, b"{}")])  # not reached — poll wins first
    reason = supervisor._run_backend_until_restart(FakeProc(exit_code=1))
    assert reason == "exited"


def test_restarts_after_threshold_unhealthy_checks(monkeypatch):
    _no_sleep(monkeypatch)
    # healthy once, then FAILURE_THRESHOLD consecutive failures -> restart
    seq = [(True, b"{}")] + [(False, b"")] * supervisor.FAILURE_THRESHOLD
    _health_seq(monkeypatch, seq)
    reason = supervisor._run_backend_until_restart(FakeProc())
    assert reason == "unhealthy"


def test_startup_grace_does_not_count_slow_boot(monkeypatch):
    _no_sleep(monkeypatch)
    # never becomes healthy; failures must not accrue until the grace elapses
    _health_seq(monkeypatch, [(False, b"")] * 20)
    grace = supervisor.STARTUP_GRACE_SECONDS
    # launched=0; two ticks inside grace (ignored), then ticks past it accrue
    _clock(monkeypatch, [0, grace - 10, grace - 5, grace + 1, grace + 2, grace + 3])
    reason = supervisor._run_backend_until_restart(FakeProc())
    assert reason == "unhealthy"  # only reached AFTER grace, proving early ticks were skipped


def test_shutdown_flag_stops_the_loop(monkeypatch):
    _no_sleep(monkeypatch)
    _health_seq(monkeypatch, [(True, b"{}")])
    supervisor._shutdown = True
    assert supervisor._run_backend_until_restart(FakeProc()) == "shutdown"


# --- helpers ----------------------------------------------------------------

def test_backend_command_dev_vs_frozen(monkeypatch):
    monkeypatch.setattr(supervisor.sys, "frozen", False, raising=False)
    monkeypatch.setattr(supervisor.sys, "executable", "python.exe")
    cmd = supervisor._backend_command()
    assert cmd[0] == "python.exe" and cmd[1].endswith("run_packaged.py")

    monkeypatch.setattr(supervisor.sys, "frozen", True, raising=False)
    monkeypatch.setattr(supervisor.sys, "executable", "jarvis-backend.exe")
    assert supervisor._backend_command() == ["jarvis-backend.exe"]


def test_pid_alive_zero_is_false():
    assert supervisor._pid_alive(0) is False


def test_state_roundtrip(monkeypatch, tmp_path):
    monkeypatch.setattr(supervisor, "_HOME", tmp_path)
    monkeypatch.setattr(supervisor, "_STATE_FILE", tmp_path / "state.json")
    supervisor._write_state(111, 222)
    state = supervisor._read_state()
    assert state["supervisor_pid"] == 111 and state["backend_pid"] == 222
    assert "started_at" in state


def test_read_state_missing_is_none(monkeypatch, tmp_path):
    monkeypatch.setattr(supervisor, "_STATE_FILE", tmp_path / "absent.json")
    assert supervisor._read_state() is None


# --- CLI dispatch -----------------------------------------------------------

def test_supervise_alias_and_unknown_command(monkeypatch):
    monkeypatch.setattr(supervisor, "_cmd_watch", lambda: 0)
    assert supervisor.main(["--supervise"]) == 0
    assert supervisor.main(["bogus"]) == 2


def test_status_reports_up_down(monkeypatch, capsys):
    monkeypatch.setattr(supervisor, "_health_url", lambda: "http://x/health")
    monkeypatch.setattr(supervisor, "_ollama_url", lambda: "http://x:11434")
    monkeypatch.setattr(supervisor, "_read_state", lambda: None)
    monkeypatch.setattr(
        supervisor, "_http_get",
        lambda url, *a, **k: (True, json.dumps({"version": "dev"}).encode()) if "health" in url else (False, b""),
    )
    assert supervisor._cmd_status() == 0
    out = capsys.readouterr().out
    assert "backend  : UP" in out and "version dev" in out
    assert "ollama   : DOWN" in out
