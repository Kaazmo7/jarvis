"""Small companion endpoint for the desk display and game-mode UI."""
from typing import Annotated

import psutil
from fastapi import APIRouter, Depends

from auth import get_current_user
from tools import spotify

router = APIRouter(prefix="/media", tags=["media"])


def _games() -> list[str]:
    names = {"steam.exe", "steamwebhelper.exe", "discord.exe"}
    return sorted({(proc.info.get("name") or "") for proc in psutil.process_iter(["name"]) if (proc.info.get("name") or "").lower() in names})


@router.get("/status")
async def media_status(_user: Annotated[str, Depends(get_current_user)]):
    return {"now_playing": await spotify.spotify_now_playing(), "apps": _games()}


@router.post("/{action}")
async def media_action(action: str, _user: Annotated[str, Depends(get_current_user)]):
    actions = {"pause": spotify.spotify_pause, "next": spotify.spotify_next, "resume": spotify.spotify_play}
    fn = actions.get(action)
    if fn is None: return {"result": "Unknown media action"}
    return {"result": await fn()}
