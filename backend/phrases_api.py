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


@router.post("")
async def create_phrase(body: PhraseCreate, _user: Annotated[str, Depends(get_current_user)]):
    phrase = body.phrase.strip()
    if not phrase:
        raise HTTPException(status_code=400, detail="phrase is required")
    action = body.action.strip().lower()
    if action not in _VALID_ACTIONS:
        raise HTTPException(status_code=400, detail="action must be 'on', 'off', 'toggle', or 'none'")
    spotify_query = body.spotify_query.strip()
    if action == "none" and not spotify_query:
        raise HTTPException(status_code=400, detail="choose a light action or a Spotify query")
    try:
        phrase_id = await memory.create_custom_phrase(
            phrase, action, body.device_filter.strip(), spotify_query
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
