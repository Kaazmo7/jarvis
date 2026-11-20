"""/memory API — view, edit, and delete what Jarvis remembers: facts, the
rolling summary, notes, and contacts (Milestone AV). Creation stays chat-driven
(the save_fact/create_note/create_contact tools); this router is the Settings
management surface. Every route requires auth.

Keys, titles, and names are arbitrary user strings, so mutations take them in
the JSON body or query params — never path segments.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import memory
from auth import get_current_user

router = APIRouter(prefix="/memory", tags=["memory"])

# main.py's DEFAULT_SESSION_ID — not imported (main includes this router;
# importing main here would be circular).
_SESSION_ID = "main"


class FactUpdate(BaseModel):
    key: str
    value: str


class PinUpdate(BaseModel):
    pinned: bool


class SummaryUpdate(BaseModel):
    content: str


class NoteUpdate(BaseModel):
    title: str
    body: str


class ContactUpdate(BaseModel):
    name: str
    email: str = ""
    phone: str = ""
    relationship: str = ""
    notes: str = ""


@router.get("")
async def overview(_user: Annotated[str, Depends(get_current_user)]):
    return {
        "facts": await memory.get_facts(),
        "summary": await memory.get_summary(_SESSION_ID),
        "notes": await memory.list_notes(),
        "contacts": await memory.list_contacts(),
    }


@router.get("/dashboard")
async def dashboard(_user: Annotated[str, Depends(get_current_user)]):
    return await memory.memory_dashboard()


@router.put("/facts")
async def put_fact(body: FactUpdate, _user: Annotated[str, Depends(get_current_user)]):
    await memory.save_fact(body.key, body.value)
    return {"ok": True}


@router.put("/facts/pin")
async def pin_fact(key: str, body: PinUpdate, _user: Annotated[str, Depends(get_current_user)]):
    if not await memory.set_fact_pinned(key, body.pinned):
        raise HTTPException(status_code=404, detail="no such fact")
    return {"ok": True}


@router.delete("/facts")
async def delete_fact(key: str, _user: Annotated[str, Depends(get_current_user)]):
    await memory.forget_fact(key)
    return {"ok": True}


@router.put("/summary")
async def put_summary(body: SummaryUpdate, _user: Annotated[str, Depends(get_current_user)]):
    # Content-only rewrite — the cursor tracks what's been folded in, which
    # editing the text doesn't change (the sleep-memory rewrite_summary rule).
    cursor = await memory.get_summary_cursor(_SESSION_ID)
    await memory.save_summary(_SESSION_ID, body.content, cursor)
    return {"ok": True}


@router.get("/note")
async def get_note(title: str, _user: Annotated[str, Depends(get_current_user)]):
    body = await memory.read_note(title)
    if body is None:
        raise HTTPException(status_code=404, detail="no such note")
    return {"title": title, "body": body}


@router.put("/notes")
async def put_note(body: NoteUpdate, _user: Annotated[str, Depends(get_current_user)]):
    await memory.create_note(body.title, body.body)
    return {"ok": True}


@router.delete("/notes")
async def delete_note(title: str, _user: Annotated[str, Depends(get_current_user)]):
    if not await memory.delete_note(title):
        raise HTTPException(status_code=404, detail="no such note")
    return {"ok": True}


@router.get("/contact")
async def get_contact(name: str, _user: Annotated[str, Depends(get_current_user)]):
    contact = await memory.get_contact(name)
    if contact is None:
        raise HTTPException(status_code=404, detail="no such contact")
    return contact


@router.put("/contacts")
async def put_contact(body: ContactUpdate, _user: Annotated[str, Depends(get_current_user)]):
    updated = await memory.update_contact(
        body.name,
        email=body.email,
        phone=body.phone,
        relationship=body.relationship,
        notes=body.notes,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="no such contact")
    return {"ok": True}


@router.delete("/contacts")
async def delete_contact(name: str, _user: Annotated[str, Depends(get_current_user)]):
    if not await memory.delete_contact(name):
        raise HTTPException(status_code=404, detail="no such contact")
    return {"ok": True}
