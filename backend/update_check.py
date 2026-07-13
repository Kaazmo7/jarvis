"""Milestone AQ (step 2) — update check for the installed app.

Step 1 (version.py) stamps a version into the build. This is the check: a daily
backend tick fetches a small public manifest (latest.json, hosted on m4tthew.org
Pages) and, when it names a newer version than the running build, records an
"update available" notice that /health and Settings → About surface with a
download link. Check-and-notify only, never an auto-download — the NSIS oneClick
installer already upgrades in place, and JARVIS_HOME keeps .env + the DB outside
the install dir so a reinstall leaves them untouched.

A dev run (version == "dev") never checks: dev == prod on this machine, and a
frozen build is the only thing an installer can replace. The manifest is public
and carries no secrets, so /health can surface it unauthenticated.
"""
import asyncio
import time

import httpx

import version
from config import get_settings

# Last check result, read by /health via get_status(). Module-level and lost on
# restart, which is fine — the next tick re-populates it within a minute.
_state: dict = {
    "available": False,
    "latest": None,
    "url": None,
    "notes": None,
    "checked_at": None,
}

# Wait before the first check so startup isn't blocked, then once a day.
_INITIAL_DELAY_SECONDS = 60
_CHECK_INTERVAL_SECONDS = 24 * 3600


def _parse(v: str) -> tuple[int, ...] | None:
    """Dotted-numeric version → tuple, or None if it isn't one (e.g. "dev")."""
    try:
        return tuple(int(p) for p in v.strip().split("."))
    except (AttributeError, ValueError):
        return None


def compare_versions(current: str, latest: str) -> str:
    """"newer" when latest > current, else "equal"/"older"; "malformed" if either
    side isn't a dotted-numeric version. Shorter versions pad with zeros so "1.0"
    and "1.0.0" compare equal."""
    c, latest_t = _parse(current), _parse(latest)
    if c is None or latest_t is None:
        return "malformed"
    width = max(len(c), len(latest_t))
    c += (0,) * (width - len(c))
    latest_t += (0,) * (width - len(latest_t))
    if latest_t > c:
        return "newer"
    if latest_t < c:
        return "older"
    return "equal"


def get_status() -> dict:
    """Public update notice for /health — no secrets, safe unauthenticated."""
    return {"available": _state["available"], "latest": _state["latest"], "url": _state["url"]}


async def check_once() -> dict:
    """Fetch the manifest and update _state. Never raises — a check failure must
    not disturb a running app. Returns the (possibly unchanged) _state."""
    settings = get_settings()
    current = version.get_version()["version"]
    # A dev build can't be replaced by the installer, and dev == prod here.
    if current == "dev" or not settings.update_manifest_url:
        return _state
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
            resp = await client.get(settings.update_manifest_url)
            resp.raise_for_status()
            manifest = resp.json()
        latest = str(manifest.get("version", ""))
        if compare_versions(current, latest) == "newer":
            _state.update(
                available=True,
                latest=latest,
                url=manifest.get("url") or "",
                notes=manifest.get("notes") or "",
            )
        else:
            _state.update(available=False, latest=latest)
    except Exception as e:
        print(f"WARNING: update check failed: {e}")
    _state["checked_at"] = time.time()
    return _state


async def run() -> None:
    """Daily update-check loop. Always created; a disabled flag or a dev build
    just makes each tick a no-op, matching the schedules loop's always-on shape."""
    while True:
        try:
            await asyncio.sleep(_INITIAL_DELAY_SECONDS)
            if get_settings().update_check_enabled:
                await check_once()
            await asyncio.sleep(_CHECK_INTERVAL_SECONDS)
        except asyncio.CancelledError:
            return
        except Exception as e:
            print(f"WARNING: update-check loop error: {e}")
            await asyncio.sleep(3600)
