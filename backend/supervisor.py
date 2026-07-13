"""Milestone AT — cross-platform process supervision.

The backend can die *or wedge* (alive but no longer serving — see the 4-day
orphaned onefile stub that motivated this). Nothing noticed, because whatever
launched it only checked "is the process alive," not "is it serving." This
supervisor owns the backend's lifecycle and judges it by ``/health``, so it
catches a crash AND a wedge.

Deliberately OS-agnostic: pure stdlib + subprocess + an HTTP poll, so the exact
same logic runs on this PC, a Mac, or the Pi satellite. The only per-OS sliver
is "start this supervisor at boot," which lives outside this file (Electron's
cross-platform openAtLogin on the desktop; a systemd/launchd one-liner elsewhere
— see docs/ops.md).

    python supervisor.py watch     # the owner: launch backend, health-restart
    python supervisor.py status    # backend / ollama — up or down
    python supervisor.py stop       # stop the running supervisor + backend
    python supervisor.py restart    # cycle the backend (live supervisor relaunches it)

`watch` is what Electron/systemd runs. `--supervise` is an accepted alias so the
packaged entry point (run_packaged.py) can route to it.
"""
import json
import logging
import os
import signal
import subprocess
import sys
import time
import urllib.request
from logging.handlers import RotatingFileHandler
from pathlib import Path

# --- Tunables (constants for now; promote to Settings only if a need appears) --
STARTUP_GRACE_SECONDS = 90      # models (whisper/kokoro) + radicale + backfill boot slowly; don't call that a wedge
HEALTH_INTERVAL_SECONDS = 30    # steady-state poll cadence once healthy
FAILURE_THRESHOLD = 3           # consecutive failed checks before we restart
MIN_BACKOFF_SECONDS = 5         # crash-loop backoff floor
MAX_BACKOFF_SECONDS = 300       # ...and ceiling, so a broken backend can't hot-spin
HEALTHY_RESET_SECONDS = 60      # a run that stayed up this long resets the backoff
GRACEFUL_TIMEOUT_SECONDS = 10   # wait after SIGTERM before hard-killing
HEALTH_TIMEOUT_SECONDS = 5

# Stable per-user home for logs + state — NOT beside the module, which in a
# packaged run is a temp extraction dir that changes every launch.
_HOME = Path(os.environ.get("JARVIS_HOME") or (Path.home() / ".jarvis"))
_STATE_FILE = _HOME / "supervisor-state.json"
_LOG_FILE = _HOME / "supervisor.log"

_BACKEND_DIR = Path(__file__).resolve().parent

log = logging.getLogger("jarvis.supervisor")


def _setup_logging() -> None:
    _HOME.mkdir(parents=True, exist_ok=True)
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    fh = RotatingFileHandler(_LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler()  # also to stdout, so Electron's [backend] console shows it
    sh.setFormatter(fmt)
    log.handlers[:] = [fh, sh]


def _health_url() -> str:
    from config import get_settings  # local import — keep the heavy app out of the supervisor
    return f"http://127.0.0.1:{get_settings().app_port}/health"


def _ollama_url() -> str:
    from config import get_settings
    return get_settings().ollama_base_url.rstrip("/")


def _http_get(url: str, timeout: float = HEALTH_TIMEOUT_SECONDS) -> tuple[bool, bytes]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return 200 <= r.status < 300, r.read()
    except Exception:
        return False, b""


def _backend_command() -> list[str]:
    """No-arg invocation runs uvicorn (run_packaged.py's default branch). Frozen:
    the packaged exe itself; dev: the venv python on run_packaged.py."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, str(_BACKEND_DIR / "run_packaged.py")]


def _pid_alive(pid: int) -> bool:
    if not pid or pid <= 0:
        return False
    if os.name == "nt":
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True, text=True,
        )
        return str(pid) in out.stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _terminate_backend(proc: subprocess.Popen) -> None:
    """Kill the backend AND its children (Radicale is a grandchild — a naive
    single-process kill would orphan it, re-creating the exact zombie bug this
    milestone exists to fix). Windows: taskkill /T reaps the tree. POSIX: the
    child is its own session leader (start_new_session), so killpg gets the group
    — SIGTERM first (lets the lifespan shutdown stop radicale cleanly), SIGKILL
    if it won't go."""
    pid = proc.pid
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
    else:
        try:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            return
        try:
            proc.wait(timeout=GRACEFUL_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
    try:
        proc.wait(timeout=5)
    except Exception:
        pass


def _kill_tree(pid: int) -> None:
    """Force-kill a pid and all descendants — used by `stop`/`restart` from a
    separate process (no Popen handle to wait on)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
    else:
        try:
            os.killpg(os.getpgid(pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass


def _write_state(supervisor_pid: int, backend_pid: int) -> None:
    _HOME.mkdir(parents=True, exist_ok=True)
    _STATE_FILE.write_text(
        json.dumps({
            "supervisor_pid": supervisor_pid,
            "backend_pid": backend_pid,
            "started_at": time.time(),
        }),
        encoding="utf-8",
    )


def _read_state() -> dict | None:
    try:
        return json.loads(_STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _spawn_backend() -> subprocess.Popen:
    kwargs: dict = {"cwd": str(_BACKEND_DIR)}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True  # own process group, so killpg won't hit the supervisor
    return subprocess.Popen(_backend_command(), **kwargs)


# Set by the signal handler so the watch loop can shut the backend down cleanly.
_shutdown = False


def _install_signal_handlers() -> None:
    def _handler(signum, _frame):
        global _shutdown
        _shutdown = True
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handler)
        except (ValueError, OSError):
            pass  # not in main thread / unsupported — best effort


def _run_backend_until_restart(proc: subprocess.Popen) -> str:
    """Watch one backend instance. Returns the reason a restart is needed
    ("exited"/"unhealthy"), or "shutdown" when asked to stop for good."""
    launched = time.monotonic()
    healthy_once = False
    failures = 0
    url = _health_url()
    while True:
        if _shutdown:
            return "shutdown"
        time.sleep(min(HEALTH_INTERVAL_SECONDS, 5) if not healthy_once else HEALTH_INTERVAL_SECONDS)
        if _shutdown:
            return "shutdown"
        if proc.poll() is not None:
            log.warning("backend process exited (code %s)", proc.returncode)
            return "exited"
        ok, _ = _http_get(url)
        if ok:
            if not healthy_once:
                log.info("backend healthy after %.0fs", time.monotonic() - launched)
            healthy_once = True
            failures = 0
            continue
        # Not answering. During the startup grace (before it's EVER been healthy)
        # that's just a slow boot, not a wedge — don't count it.
        if not healthy_once and (time.monotonic() - launched) < STARTUP_GRACE_SECONDS:
            continue
        failures += 1
        log.warning("health check failed (%d/%d)", failures, FAILURE_THRESHOLD)
        if failures >= FAILURE_THRESHOLD:
            return "unhealthy"


def _cmd_watch() -> int:
    _setup_logging()
    _install_signal_handlers()

    # Single-owner guard: refuse to run a second supervisor, and refuse to spawn
    # a duplicate on top of a backend we didn't start (both would fight over the
    # port). The migration case — a manually-started backend already on :8000 —
    # lands here, telling the user to stop it first.
    state = _read_state()
    if state and _pid_alive(state.get("supervisor_pid", 0)) and state["supervisor_pid"] != os.getpid():
        log.error("another supervisor is already running (pid %s); exiting", state["supervisor_pid"])
        return 1
    if _http_get(_health_url())[0]:
        log.error(
            "a backend is already serving on the health port that this supervisor "
            "did not start; refusing to spawn a duplicate. Stop it first "
            "(supervisor.py stop, or close it), then start the supervisor."
        )
        return 1

    log.info("supervisor starting (pid %s)", os.getpid())
    backoff = MIN_BACKOFF_SECONDS
    try:
        while not _shutdown:
            proc = _spawn_backend()
            run_start = time.monotonic()
            log.info("launched backend (pid %s)", proc.pid)
            _write_state(os.getpid(), proc.pid)

            reason = _run_backend_until_restart(proc)
            if reason == "shutdown":
                log.info("shutdown requested; stopping backend")
                _terminate_backend(proc)
                break

            log.warning("restarting backend (reason: %s)", reason)
            _terminate_backend(proc)

            # Crash-loop backoff: a run that stayed up long enough resets it; a
            # quick death (bad config, port taken) ramps the wait up to the cap.
            uptime = time.monotonic() - run_start
            backoff = MIN_BACKOFF_SECONDS if uptime >= HEALTHY_RESET_SECONDS else min(backoff * 2, MAX_BACKOFF_SECONDS)
            log.info("waiting %ds before relaunch", backoff)
            for _ in range(backoff):
                if _shutdown:
                    break
                time.sleep(1)
    finally:
        try:
            _STATE_FILE.unlink()
        except OSError:
            pass
    log.info("supervisor stopped")
    return 0


def _cmd_status() -> int:
    ok, body = _http_get(_health_url())
    if ok:
        try:
            v = json.loads(body).get("version", "?")
        except ValueError:
            v = "?"
        print(f"backend  : UP    {_health_url()}  (version {v})")
    else:
        print(f"backend  : DOWN  {_health_url()}")
    ollama_ok, _ = _http_get(_ollama_url())
    print(f"ollama   : {'UP' if ollama_ok else 'DOWN'}  {_ollama_url()}")
    state = _read_state()
    if state and _pid_alive(state.get("supervisor_pid", 0)):
        print(f"watchdog : armed (supervisor pid {state['supervisor_pid']}, every {HEALTH_INTERVAL_SECONDS}s)")
    else:
        print("watchdog : not running")
    print("tunnel   : managed separately (cloudflared service)")
    return 0 if ok else 1


def _cmd_stop() -> int:
    state = _read_state()
    if not state:
        print("no supervisor state found — nothing to stop")
        return 1
    spid, bpid = state.get("supervisor_pid", 0), state.get("backend_pid", 0)
    stopped = False
    # Ask the supervisor to stop first — on POSIX its SIGTERM handler tree-kills
    # the backend cleanly; on Windows /T on the supervisor reaps the whole tree.
    if _pid_alive(spid):
        if os.name == "nt":
            _kill_tree(spid)
        else:
            try:
                os.kill(spid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                pass
            for _ in range(GRACEFUL_TIMEOUT_SECONDS):
                if not _pid_alive(spid):
                    break
                time.sleep(1)
            if _pid_alive(spid):
                _kill_tree(spid)
        stopped = True
    if _pid_alive(bpid):  # supervisor gone/unresponsive — reap the backend tree directly
        _kill_tree(bpid)
        stopped = True
    # The supervisor was hard-killed from outside, so its own cleanup never ran —
    # remove its state file here so a later `watch`/`status` sees a clean slate.
    try:
        _STATE_FILE.unlink()
    except OSError:
        pass
    print("stopped" if stopped else "nothing running")
    return 0


def _cmd_restart() -> int:
    """Cycle just the backend: kill its tree and let the live supervisor's
    health loop relaunch it. Needs a running supervisor."""
    state = _read_state()
    if not state or not _pid_alive(state.get("supervisor_pid", 0)):
        print("no running supervisor — start it with `supervisor.py watch`")
        return 1
    bpid = state.get("backend_pid", 0)
    if _pid_alive(bpid):
        _kill_tree(bpid)
        print("backend killed; supervisor will relaunch it")
    else:
        print("no live backend recorded; supervisor will relaunch on its next check")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    args = ["watch" if a == "--supervise" else a for a in argv]
    cmd = args[0] if args else "watch"
    dispatch = {
        "watch": _cmd_watch,
        "status": _cmd_status,
        "stop": _cmd_stop,
        "restart": _cmd_restart,
    }
    if cmd not in dispatch:
        print(f"usage: supervisor.py {{{'|'.join(dispatch)}}}")
        return 2
    return dispatch[cmd]()


if __name__ == "__main__":
    raise SystemExit(main())
