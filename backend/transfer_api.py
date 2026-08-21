"""Portable, intentionally non-secret export/import of personal Jarvis setup."""
from typing import Annotated, Any

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import envfile
import memory
import setup_api
from auth import get_current_user
from config import Settings, get_settings

router = APIRouter(prefix="/transfer", tags=["transfer"])


class TransferImport(BaseModel):
    version: int
    settings: dict[str, Any] = {}
    phrases: list[dict[str, Any]] = []


@router.get("/export")
async def export_transfer(_user: Annotated[str, Depends(get_current_user)]):
    settings = get_settings()
    # Secrets cannot escape this route, including masked forms: an export is
    # intended to be safe to store in a private repo or move between PCs.
    values = {
        name: getattr(settings, name)
        for name, meta in setup_api._FIELDS.items() if not meta.secret
    }
    return {"version": 1, "settings": values, "phrases": await memory.list_custom_phrases()}


@router.post("/import")
async def import_transfer(body: TransferImport, _user: Annotated[str, Depends(get_current_user)]):
    if body.version != 1:
        raise HTTPException(status_code=400, detail="Unsupported Jarvis export version")
    allowed = {name for name, meta in setup_api._FIELDS.items() if not meta.secret}
    unknown = sorted(set(body.settings) - allowed)
    if unknown:
        raise HTTPException(status_code=422, detail=f"Unsupported or secret settings: {unknown}")
    merged = get_settings().model_dump()
    merged.update(body.settings)
    try:
        validated = Settings.model_validate(merged)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Invalid settings: {exc}")
    if body.settings:
        envfile.write_env_values({name.upper(): setup_api._serialize(getattr(validated, name)) for name in body.settings})
        get_settings.cache_clear()
    imported = 0
    for phrase in body.phrases:
        try:
            await memory.create_custom_phrase(
                str(phrase["phrase"]), str(phrase["action"]), str(phrase.get("device_filter", "")),
                str(phrase.get("spotify_query", "")), phrase.get("brightness_pct"), str(phrase.get("rgb_color", "")),
            )
            imported += 1
        except (KeyError, TypeError, ValueError, aiosqlite.IntegrityError):
            # Existing phrase names are intentionally left untouched; malformed
            # rows don't prevent a good backup from restoring the rest.
            continue
    return {"settings_imported": len(body.settings), "phrases_imported": imported}
