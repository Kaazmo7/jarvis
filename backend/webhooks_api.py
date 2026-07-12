"""/webhooks API — create, list, toggle, and delete webhook ingress hooks
(Milestone AL). Every route here requires the app JWT (get_current_user); the
per-hook bearer token authenticates the public POST /hooks/{name} in main.py,
not these management routes. The hook token is returned exactly once, at
creation — list only ever returns metadata.
"""
import re
from typing import Annotated

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import memory
import webhooks
from auth import get_current_user

router = APIRouter(prefix="/webhooks", tags=["webhooks"])

# Hook names go straight into a URL path segment — keep them URL-safe.
_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class WebhookCreate(BaseModel):
    name: str
    prompt_template: str


class WebhookUpdate(BaseModel):
    enabled: bool


@router.post("")
async def create_webhook(body: WebhookCreate, _user: Annotated[str, Depends(get_current_user)]):
    name = body.name.strip().lower()
    if not _NAME_RE.match(name):
        raise HTTPException(
            status_code=400,
            detail="name must be lowercase letters, digits, and hyphens (e.g. 'door-open')",
        )
    if not body.prompt_template.strip():
        raise HTTPException(status_code=400, detail="prompt_template is required")
    token = webhooks.new_token()
    try:
        webhook_id = await memory.create_webhook(
            name, webhooks.hash_token(token), body.prompt_template.strip()
        )
    except aiosqlite.IntegrityError:
        raise HTTPException(status_code=409, detail=f"a webhook named '{name}' already exists")
    return {"id": webhook_id, "name": name, "token": token, "url": f"/hooks/{name}"}


@router.get("")
async def list_webhooks(_user: Annotated[str, Depends(get_current_user)]):
    return await memory.list_webhooks()


@router.put("/{webhook_id}")
async def update_webhook(
    webhook_id: int,
    body: WebhookUpdate,
    _user: Annotated[str, Depends(get_current_user)],
):
    if not await memory.set_webhook_enabled(webhook_id, body.enabled):
        raise HTTPException(status_code=404, detail="no such webhook")
    return {"ok": True}


@router.delete("/{webhook_id}")
async def delete_webhook(webhook_id: int, _user: Annotated[str, Depends(get_current_user)]):
    if not await memory.delete_webhook(webhook_id):
        raise HTTPException(status_code=404, detail="no such webhook")
    return {"ok": True}
