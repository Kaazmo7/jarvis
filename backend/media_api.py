"""Small companion endpoint for the desk display and game-mode UI."""
from typing import Annotated

import psutil
from fastapi import APIRouter, Depends, HTTPException

from auth import get_current_user
from tools import spotify

router = APIRouter(prefix="/media", tags=["media"])


def _games() -> list[str]:
    names = {"steam.exe", "steamwebhelper.exe", "discord.exe"}
    return sorted({(proc.info.get("name") or "") for proc in psutil.process_iter(["name"]) if (proc.info.get("name") or "").lower() in names})


@router.get("/status")
async def media_status(_user: Annotated[str, Depends(get_current_user)]):
    return {"spotify": await spotify.spotify_status(), "queue": await spotify.spotify_queue(), "playlists": await spotify.spotify_playlists(), "apps": _games()}


@router.post("/playlist")
async def media_playlist(uri: str, _user: Annotated[str, Depends(get_current_user)]):
    return {"result": await spotify.spotify_play_playlist(uri)}


@router.post("/{action}")
async def media_action(action: str, _user: Annotated[str, Depends(get_current_user)]):
    actions = {"pause": spotify.spotify_pause, "next": spotify.spotify_next, "resume": spotify.spotify_play}
    fn = actions.get(action)
    if fn is None:
        raise HTTPException(404, "Unknown media action")
    return {"result": await fn()}


@router.post("/volume/{level}")
async def media_volume(level: int, _user: Annotated[str, Depends(get_current_user)]):
    return {"result": await spotify.spotify_volume(max(0, min(100, level)))}
