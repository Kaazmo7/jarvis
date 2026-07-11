"""/schedules API — list, pause/resume, and delete recurring scheduled tasks
(Milestone Z). Creation is chat-only (the approval-gated schedule_task tool);
this router is the Settings management surface. Every route requires auth.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import memory
from auth import get_current_user

router = APIRouter(prefix="/schedules", tags=["schedules"])


class ScheduleUpdate(BaseModel):
    enabled: bool


@router.get("")
async def list_schedules(_user: Annotated[str, Depends(get_current_user)]):
    return await memory.list_schedules()


@router.put("/{schedule_id}")
async def update_schedule(
    schedule_id: int,
    body: ScheduleUpdate,
    _user: Annotated[str, Depends(get_current_user)],
):
    if not await memory.set_schedule_enabled(schedule_id, body.enabled):
        raise HTTPException(status_code=404, detail="no such schedule")
    return {"ok": True}


@router.delete("/{schedule_id}")
async def delete_schedule(schedule_id: int, _user: Annotated[str, Depends(get_current_user)]):
    if not await memory.delete_schedule(schedule_id):
        raise HTTPException(status_code=404, detail="no such schedule")
    return {"ok": True}
