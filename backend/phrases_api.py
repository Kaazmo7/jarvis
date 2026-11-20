"""/phrases API — create, list, and delete custom zero-LLM voice/chat phrases.

Every route requires the app JWT (get_current_user). Unlike write_skill (the
agent authors skills), a phrase is only ever created here — quick_commands.py
only reads/matches, the model never writes one, since the whole point is a
trigger that never reaches the LLM in the first place.
"""
from typing import Annotated

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import memory
from auth import get_current_user

router = APIRouter(prefix="/phrases", tags=["phrases"])

_VALID_ACTIONS = {"on", "off", "toggle", "none"}


class PhraseCreate(BaseModel):
    phrase: str
    action: str
    device_filter: str = ""
    spotify_query: str = ""
    brightness_pct: int | None = None
    rgb_color: str = ""


@router.post("")
async def create_phrase(body: PhraseCreate, _user: Annotated[str, Depends(get_current_user)]):
    phrase = body.phrase.strip()
    if not phrase:
        raise HTTPException(status_code=400, detail="phrase is required")
    action = body.action.strip().lower()
    if action not in _VALID_ACTIONS:
        raise HTTPException(status_code=400, detail="action must be 'on', 'off', 'toggle', or 'none'")
    spotify_query = body.spotify_query.strip()
    brightness_pct = body.brightness_pct
    if brightness_pct is not None and not 1 <= brightness_pct <= 100:
        raise HTTPException(status_code=400, detail="brightness_pct must be between 1 and 100")
    rgb_color = body.rgb_color.strip()
    if rgb_color:
        try:
            values = [int(part.strip()) for part in rgb_color.split(",")]
        except ValueError:
            values = []
        if len(values) != 3 or any(value < 0 or value > 255 for value in values):
            raise HTTPException(status_code=400, detail="rgb_color must be three comma-separated values from 0 to 255")
    if action == "none" and not spotify_query:
        raise HTTPException(status_code=400, detail="choose a light action or a Spotify query")
    try:
        phrase_id = await memory.create_custom_phrase(
            phrase, action, body.device_filter.strip(), spotify_query, brightness_pct, rgb_color
        )
    except aiosqlite.IntegrityError:
        raise HTTPException(status_code=409, detail=f"the phrase '{phrase}' is already registered")
    return {"id": phrase_id}


@router.get("")
async def list_phrases(_user: Annotated[str, Depends(get_current_user)]):
    return await memory.list_custom_phrases()


@router.delete("/{phrase_id}")
async def delete_phrase(phrase_id: int, _user: Annotated[str, Depends(get_current_user)]):
    if not await memory.delete_custom_phrase(phrase_id):
        raise HTTPException(status_code=404, detail="no such phrase")
    return {"ok": True}
