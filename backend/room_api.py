"""Automatic Home Assistant room inventory, kept separate from LLM tool text."""
from typing import Annotated

from fastapi import APIRouter, Depends

from auth import get_current_user
from config import get_settings
from tools import homeassistant

router = APIRouter(prefix="/room", tags=["room"])


@router.get("/lights")
async def lights(_user: Annotated[str, Depends(get_current_user)]):
    """Live normalized inventory. New HA lights appear without manual setup."""
    configured = bool(get_settings().homeassistant_url and get_settings().homeassistant_token)
    return {"configured": configured, "lights": await homeassistant.discover_lights()}
