import asyncio
import base64
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import mss
import mss.tools

from config import get_settings

TIMEOUT_SECONDS = 30
_MAX_READ_CHARS = 8000

# Milestone AP — the Docker sandbox tier for run_code("python", …).
_DOCKER_IMAGE = "python:3.12-slim"
_DOCKER_MEMORY = "512m"
_DOCKER_CPUS = "1"
_DOCKER_MISSING_MSG = (
    "Code sandbox is set to 'docker' but the 'docker' command wasn't found. Install Docker "
    "Desktop and make sure it's running, or set CODE_SANDBOX=off in Settings. Sandboxed code "
    "is never run on the host as a fallback."
)
_DOCKER_BROKEN_MSG = (
    "Code sandbox is set to 'docker' but Docker couldn't run the container (is Docker Desktop "
    "running?). Start Docker, or set CODE_SANDBOX=off in Settings. The code was NOT run on the host."
)

# Milestone AP — env hygiene: a child process should inherit only what it needs
# to run, not the backend's whole environment (which may carry secrets exported
# into the shell). Keep the Windows and POSIX essentials; drop everything else.
_ENV_KEEP = {
    "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE",
    "TEMP", "TMP", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
    "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA",
    "HOME", "USER", "TMPDIR", "LANG",
}


def _minimal_env() -> dict:
    """The trimmed environment passed to every child process (host runs and the
    docker CLI itself). Case-insensitive key match — Windows env keys vary."""
    return {k: v for k, v in os.environ.items() if k.upper() in _ENV_KEEP}


def _format_result(result: subprocess.CompletedProcess) -> str:
    output = (result.stdout or "") + (result.stderr or "")
    return output.strip() or f"(no output, exit code {result.returncode})"


def _docker_python_args(code: str, scratch: str) -> list[str]:
    """The docker command for one sandboxed python run: no network, no host
    filesystem beyond a per-invocation scratch dir mounted at /work, and hard
    memory/CPU caps. Kept as its own function so tests pin the construction."""
    return [
        "docker", "run", "--rm",
        "--network", "none",
        "--memory", _DOCKER_MEMORY,
        "--cpus", _DOCKER_CPUS,
        "-v", f"{scratch}:/work",
        "-w", "/work",
        _DOCKER_IMAGE,
        "python", "-c", code,
    ]


def _run_python_docker(code: str) -> str:
    scratch = tempfile.mkdtemp(prefix="jarvis-sandbox-")
    try:
        result = subprocess.run(
            _docker_python_args(code, scratch),
            capture_output=True, text=True, timeout=TIMEOUT_SECONDS, env=_minimal_env(),
        )
    except FileNotFoundError:
        return _DOCKER_MISSING_MSG  # docker binary absent — degrade, never host fallback
    except subprocess.TimeoutExpired:
        return f"Timed out after {TIMEOUT_SECONDS}s"
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    if result.returncode == 125:
        # docker's own exit code for "couldn't run the container" (daemon down,
        # bad image) — distinct from the program's exit code. Degrade, don't
        # surface a daemon error as if it were the code's output.
        detail = f"\n{result.stderr.strip()}" if result.stderr and result.stderr.strip() else ""
        return _DOCKER_BROKEN_MSG + detail
    return _format_result(result)


def _run_code(language: str, code: str) -> str:
    if language == "python":
        # Milestone AP — sandbox only the "compute something" python path; a
        # network-none Linux container can't run powershell and can't act on the
        # host, which is the whole point of the other two.
        if get_settings().code_sandbox == "docker":
            return _run_python_docker(code)
        args = [sys.executable, "-c", code]
    elif language == "powershell":
        args = ["powershell", "-Command", code]
    else:
        return f"Unsupported language: {language}. Use 'python' or 'powershell'."
    try:
        result = subprocess.run(
            args, capture_output=True, text=True, timeout=TIMEOUT_SECONDS, env=_minimal_env()
        )
    except subprocess.TimeoutExpired:
        return f"Timed out after {TIMEOUT_SECONDS}s"
    return _format_result(result)


def _run_shell(command: str) -> str:
    # Windows is the production target; /bin/sh covers macOS/Linux dev boxes.
    args = ["cmd", "/c", command] if os.name == "nt" else ["/bin/sh", "-c", command]
    try:
        result = subprocess.run(
            args, capture_output=True, text=True,
            timeout=TIMEOUT_SECONDS, env=_minimal_env(),
        )
    except subprocess.TimeoutExpired:
        return f"Timed out after {TIMEOUT_SECONDS}s"
    return _format_result(result)


def _read_file(path: str) -> str:
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    if len(text) > _MAX_READ_CHARS:
        return text[:_MAX_READ_CHARS] + "\n[truncated]"
    return text


def _write_file(path: str, content: str) -> str:
    Path(path).write_text(content, encoding="utf-8")
    return f"Wrote {len(content)} characters to {path}"


def _list_dir(path: str) -> str:
    entries = sorted(Path(path).iterdir(), key=lambda p: p.name)
    if not entries:
        return "(empty directory)"
    return "\n".join(f"{'<dir>' if e.is_dir() else '<file>'} {e.name}" for e in entries)


def _open_app(name: str) -> str:
    subprocess.Popen(["cmd", "/c", "start", "", name])
    return f"Launched {name}"


def _screenshot() -> str:
    """Returns the screenshot as base64-encoded PNG — not literal tool-result
    text, consumed specially by agent._append_tool_result."""
    try:
        with mss.MSS() as sct:
            raw = sct.grab(sct.monitors[1])  # index 0 is the "all monitors" bbox; 1 is primary
            png_bytes = mss.tools.to_png(raw.rgb, raw.size)
        return base64.b64encode(png_bytes).decode("ascii")
    except Exception as e:
        return f"Error capturing screenshot: {e}"


async def run_code(language: str, code: str) -> str:
    return await asyncio.to_thread(_run_code, language, code)


async def run_shell(command: str) -> str:
    return await asyncio.to_thread(_run_shell, command)


async def read_file(path: str) -> str:
    return await asyncio.to_thread(_read_file, path)


async def write_file(path: str, content: str) -> str:
    return await asyncio.to_thread(_write_file, path, content)


async def list_dir(path: str) -> str:
    return await asyncio.to_thread(_list_dir, path)


async def open_app(name: str) -> str:
    return await asyncio.to_thread(_open_app, name)


async def screenshot() -> str:
    return await asyncio.to_thread(_screenshot)
