"""Explicit PC actions for the native local voice loop only."""
import asyncio
import ctypes
import re
import time
from dataclasses import dataclass

from tools.computer import open_app

_APP_ALIASES = {"steam": "Steam", "discord": "Discord", "spotify": "Spotify"}
_REQUEST_RE = re.compile(r"^(?:open|launch|start)\s+(?:the\s+)?(?P<app>[a-z]+)\.?$", re.I)
_LOCAL_ACTIONS = {
    "volume up": ("volume up", "volume_up"),
    "turn volume up": ("volume up", "volume_up"),
    "volume down": ("volume down", "volume_down"),
    "turn volume down": ("volume down", "volume_down"),
    "mute": ("toggle audio mute", "mute"),
    "mute audio": ("toggle audio mute", "mute"),
    "mute computer": ("toggle audio mute", "mute"),
    "lock screen": ("lock this computer", "lock"),
    "lock computer": ("lock this computer", "lock"),
}
_CONFIRM = {"confirm", "yes", "do it", "go ahead"}
_CANCEL = {"cancel", "never mind", "no"}
_CONFIRM_SECONDS = 10


@dataclass
class PendingLocalAction:
    app: str
    expires_at: float
    action: str = "open"


def _normalize(text: str) -> str:
    return " ".join(text.lower().strip().rstrip(".!?").split())


def request(text: str) -> PendingLocalAction | None:
    normalized = _normalize(text)
    match = _REQUEST_RE.match(normalized)
    if match is None:
        requested = _LOCAL_ACTIONS.get(normalized)
        if requested is None:
            return None
        label, action = requested
        return PendingLocalAction(label, time.monotonic() + _CONFIRM_SECONDS, action)
    app = _APP_ALIASES.get(match.group("app"))
    return PendingLocalAction(app, time.monotonic() + _CONFIRM_SECONDS) if app else None


def _send_media_key(key: int, presses: int = 1) -> None:
    if not hasattr(ctypes, "windll"):
        raise RuntimeError("Local media controls are available on Windows only.")
    for _ in range(presses):
        ctypes.windll.user32.keybd_event(key, 0, 0, 0)
        ctypes.windll.user32.keybd_event(key, 0, 2, 0)


def _run_local(action: str, label: str) -> str:
    if action == "open":
        # This case is async in the public wrapper, retained here only for
        # exhaustive action handling.
        raise RuntimeError("App launches use open_app directly.")
    if action == "lock":
        if not hasattr(ctypes, "windll"):
            return "Lock screen is available on Windows only."
        if not ctypes.windll.user32.LockWorkStation():
            return "Windows could not lock the screen."
        return "Locked this computer."
    keys = {"volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD}
    _send_media_key(keys[action], 5 if action.startswith("volume_") else 1)
    return f"Adjusted {label}."


async def resolve(text: str, pending: PendingLocalAction | None) -> tuple[str, PendingLocalAction | None] | None:
    if pending is None:
        return None
    if time.monotonic() > pending.expires_at:
        return ("That confirmation expired.", None)
    normalized = _normalize(text)
    if normalized in _CANCEL:
        return ("Cancelled.", None)
    if normalized in _CONFIRM:
        if pending.action == "open":
            return (await open_app(pending.app), None)
        return (await asyncio.to_thread(_run_local, pending.action, pending.app), None)
    return None


def prompt(pending: PendingLocalAction) -> str:
    return f"I can {pending.app}. Say confirm within {_CONFIRM_SECONDS} seconds, or cancel."
