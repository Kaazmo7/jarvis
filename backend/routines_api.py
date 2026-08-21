from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
import memory
from auth import get_current_user
from scenes_api import _run

router = APIRouter(prefix="/routines", tags=["routines"])
class RoutineUpdate(BaseModel):
    enabled: bool = False
    scene_trigger: str = ""
    schedule: str = ""
    condition: str = ""

@router.get("")
async def list_routines(_user: Annotated[str, Depends(get_current_user)]): return await memory.list_routines()
@router.put("/{routine_id}")
async def update_routine(routine_id: int, body: RoutineUpdate, _user: Annotated[str, Depends(get_current_user)]):
    if not await memory.update_routine(routine_id, body.enabled, body.scene_trigger, body.schedule, body.condition): raise HTTPException(404, "No such routine")
    return {"ok": True}
@router.post("/{routine_id}/run")
async def run_routine(routine_id: int, _user: Annotated[str, Depends(get_current_user)]):
    routine = next((item for item in await memory.list_routines() if item["id"] == routine_id), None)
    if routine is None: raise HTTPException(404, "No such routine")
    scene = await memory.find_room_scene_trigger(routine["scene_trigger"])
    if scene is None: raise HTTPException(422, "Create a scene with this trigger before running the routine")
    return {"results": await _run(scene)}
