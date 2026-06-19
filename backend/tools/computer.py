import asyncio
import base64
import subprocess
import sys
from pathlib import Path

import mss
import mss.tools

TIMEOUT_SECONDS = 30
_MAX_READ_CHARS = 8000


def _format_result(result: subprocess.CompletedProcess) -> str:
    output = (result.stdout or "") + (result.stderr or "")
    return output.strip() or f"(no output, exit code {result.returncode})"


def _run_code(language: str, code: str) -> str:
    if language == "python":
        args = [sys.executable, "-c", code]
    elif language == "powershell":
        args = ["powershell", "-Command", code]
    else:
        return f"Unsupported language: {language}. Use 'python' or 'powershell'."
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        return f"Timed out after {TIMEOUT_SECONDS}s"
    return _format_result(result)


def _run_shell(command: str) -> str:
    try:
        result = subprocess.run(
            ["cmd", "/c", command], capture_output=True, text=True, timeout=TIMEOUT_SECONDS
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
