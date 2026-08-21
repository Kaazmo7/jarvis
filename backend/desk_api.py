"""One compact, best-effort snapshot for the passive desk display."""
from typing import Annotated

from fastapi import APIRouter, Depends

from auth import get_current_user
from tools import homeassistant, spotify, weather
from tools.calendar import list_events

router = APIRouter(prefix="/desk", tags=["desk"])


@router.get("/snapshot")
async def snapshot(_user: Annotated[str, Depends(get_current_user)]):
    sensors = await homeassistant.discover_room_status()
    presence = next((item for item in sensors if item["kind"] in {"occupancy", "motion"}), None)
    return {
        "weather": await weather.get_weather(when="now"),
        "calendar": await list_events(1),
        "now_playing": await spotify.spotify_now_playing(),
        "presence": presence,
    }
