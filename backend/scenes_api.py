"""Owner-authenticated structured scenes and their deliberate direct runner."""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

import memory
from auth import get_current_user
from tools import homeassistant, spotify
from tools.computer import open_app

router = APIRouter(prefix="/scenes", tags=["scenes"])


class SceneAction(BaseModel):
    kind: Literal["lights", "spotify", "launch"]
    target: str = ""
    action: Literal["on", "off", "toggle", "play"] = "on"
    brightness_pct: int | None = Field(default=None, ge=1, le=100)
    rgb_color: str = ""


class SceneCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    trigger: str = Field(min_length=1, max_length=120)
    actions: list[SceneAction] = Field(min_length=1, max_length=12)


def _validate_action(action: SceneAction) -> None:
    if action.kind == "launch" and action.target.lower() not in {"steam", "discord", "spotify"}:
        raise HTTPException(status_code=422, detail="Scenes may only launch Steam, Discord, or Spotify")
    if action.kind == "spotify" and not action.target:
        raise HTTPException(status_code=422, detail="A Spotify scene action needs a search query")
    if action.rgb_color:
        try: values = [int(v.strip()) for v in action.rgb_color.split(",")]
        except ValueError: values = []
        if len(values) != 3 or any(v < 0 or v > 255 for v in values):
            raise HTTPException(status_code=422, detail="RGB color must be r,g,b from 0 to 255")


async def _run(scene: dict) -> list[str]:
    results: list[str] = []
    for raw in scene["actions"]:
        action = SceneAction.model_validate(raw)
        if action.kind == "lights":
            results.append(await homeassistant.set_scene_light_state(action.target or None, action.action, action.brightness_pct, action.rgb_color))
        elif action.kind == "spotify":
            results.append(await spotify.spotify_play(action.target))
        else:
            results.append(await open_app(action.target))
    return results


@router.get("")
async def list_scenes(_user: Annotated[str, Depends(get_current_user)]): return await memory.list_room_scenes()


@router.post("")
async def create_scene(body: SceneCreate, _user: Annotated[str, Depends(get_current_user)]):
    for action in body.actions: _validate_action(action)
    try: scene_id = await memory.create_room_scene(body.name, body.trigger, [a.model_dump() for a in body.actions])
    except Exception as exc: raise HTTPException(status_code=409, detail=f"Scene name or trigger already exists: {exc}")
    return {"id": scene_id}


@router.post("/{scene_id}/run")
async def run_scene(scene_id: int, _user: Annotated[str, Depends(get_current_user)]):
    scene = await memory.get_room_scene(scene_id)
    if scene is None: raise HTTPException(status_code=404, detail="No such scene")
    return {"name": scene["name"], "results": await _run(scene)}


@router.delete("/{scene_id}")
async def delete_scene(scene_id: int, _user: Annotated[str, Depends(get_current_user)]):
    if not await memory.delete_room_scene(scene_id): raise HTTPException(status_code=404, detail="No such scene")
    return {"ok": True}
