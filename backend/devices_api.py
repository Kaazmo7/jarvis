"""/devices API — mint, list, and revoke long-lived voice-satellite tokens
(Milestone F). Every route requires auth (same get_current_user dependency as
the rest of the app). The token string is returned exactly once, at creation;
GET only ever lists metadata.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import memory
from auth import create_device_token, get_current_user
from config import Settings, get_settings

router = APIRouter(prefix="/devices", tags=["devices"])


class DeviceCreate(BaseModel):
    name: str


@router.post("")
async def create_device(
    body: DeviceCreate,
    _user: Annotated[str, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="name is required")
    jti, token = create_device_token(settings)
    await memory.create_device_token(jti, name)
    return {"id": jti, "name": name, "token": token}


@router.get("")
async def list_devices(_user: Annotated[str, Depends(get_current_user)]):
    return await memory.list_device_tokens()


@router.delete("/{device_id}")
async def revoke_device(device_id: str, _user: Annotated[str, Depends(get_current_user)]):
    if not await memory.delete_device_token(device_id):
        raise HTTPException(status_code=404, detail="no such device")
    return {"ok": True}
