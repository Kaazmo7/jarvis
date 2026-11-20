"""Automatic Home Assistant room inventory, kept separate from LLM tool text."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth import get_current_user
from config import get_settings
from tools import homeassistant

router = APIRouter(prefix="/room", tags=["room"])


class BrightnessRequest(BaseModel):
    brightness_pct: int


@router.get("/lights")
async def lights(_user: Annotated[str, Depends(get_current_user)]):
    """Live normalized inventory. New HA lights appear without manual setup."""
    configured = bool(get_settings().homeassistant_url and get_settings().homeassistant_token)
    return {"configured": configured, "lights": await homeassistant.discover_lights()}


@router.get("/status")
async def room_status(_user: Annotated[str, Depends(get_current_user)]):
    configured = bool(get_settings().homeassistant_url and get_settings().homeassistant_token)
    return {"configured": configured, "sensors": await homeassistant.discover_room_status()}


@router.post("/lights/{entity_id:path}/{action}")
async def control_light(
    entity_id: str, action: str, _user: Annotated[str, Depends(get_current_user)]
):
    """Direct dashboard control for a discovered light, without an LLM turn."""
    if not entity_id.startswith("light.") or action not in {"on", "off", "toggle"}:
        raise HTTPException(status_code=400, detail="Only on/off/toggle actions for lights are supported")
    result = await homeassistant.control_device(entity_id, action)
    if result.startswith("Home Assistant error:") or result.startswith("No device"):
        raise HTTPException(status_code=502, detail=result)
    return {"result": result}


@router.put("/lights/{entity_id:path}")
async def set_light_brightness(
    entity_id: str, body: BrightnessRequest, _user: Annotated[str, Depends(get_current_user)]
):
    if not entity_id.startswith("light."):
        raise HTTPException(status_code=400, detail="Only lights support brightness")
    result = await homeassistant.set_brightness(entity_id, body.brightness_pct)
    if result.startswith("Home Assistant error:") or result.startswith("No device"):
        raise HTTPException(status_code=502, detail=result)
    return {"result": result}
