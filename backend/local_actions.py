"""Explicit PC actions for the native local voice loop only."""
import re
import time
from dataclasses import dataclass

from tools.computer import open_app

_APP_ALIASES = {"steam": "Steam", "discord": "Discord", "spotify": "Spotify"}
_REQUEST_RE = re.compile(r"^(?:open|launch|start)\s+(?:the\s+)?(?P<app>[a-z]+)\.?$", re.I)
_CONFIRM = {"confirm", "yes", "do it", "go ahead"}
_CANCEL = {"cancel", "never mind", "no"}
_CONFIRM_SECONDS = 10


@dataclass
class PendingLocalAction:
    app: str
    expires_at: float


def _normalize(text: str) -> str:
    return " ".join(text.lower().strip().rstrip(".!?").split())


def request(text: str) -> PendingLocalAction | None:
    match = _REQUEST_RE.match(_normalize(text))
    if match is None:
        return None
    app = _APP_ALIASES.get(match.group("app"))
    return PendingLocalAction(app, time.monotonic() + _CONFIRM_SECONDS) if app else None


async def resolve(text: str, pending: PendingLocalAction | None) -> tuple[str, PendingLocalAction | None] | None:
    if pending is None:
        return None
    if time.monotonic() > pending.expires_at:
        return ("That confirmation expired.", None)
    normalized = _normalize(text)
    if normalized in _CANCEL:
        return ("Cancelled.", None)
    if normalized in _CONFIRM:
        return (await open_app(pending.app), None)
    return None


def prompt(pending: PendingLocalAction) -> str:
    return f"I can open {pending.app}. Say confirm within {_CONFIRM_SECONDS} seconds, or cancel."
