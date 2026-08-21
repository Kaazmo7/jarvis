"""Owner-reviewed file organization for the local Downloads folder."""
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth import get_current_user

router = APIRouter(prefix="/organizer", tags=["organizer"])
_DOWNLOADS = Path.home() / "Downloads"
_GROUPS = {"Documents": {".pdf", ".doc", ".docx", ".txt", ".md"}, "Images": {".png", ".jpg", ".jpeg", ".webp", ".gif"}, "Archives": {".zip", ".rar", ".7z"}, "Installers": {".exe", ".msi", ".dmg", ".deb"}}

def _category(path: Path) -> str:
    return next((name for name, suffixes in _GROUPS.items() if path.suffix.lower() in suffixes), "Other")

def _plan() -> list[dict]:
    if not _DOWNLOADS.exists(): return []
    return [{"name": path.name, "category": _category(path), "size": path.stat().st_size} for path in sorted(_DOWNLOADS.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True) if path.is_file() and path.parent == _DOWNLOADS and "Jarvis Organized" not in str(path)] [:80]

class ApplyRequest(BaseModel): names: list[str]

@router.get("/plan")
async def plan(_user: Annotated[str, Depends(get_current_user)]): return {"files": _plan()}

@router.post("/apply")
async def apply(body: ApplyRequest, _user: Annotated[str, Depends(get_current_user)]):
    moved = []
    for name in body.names[:80]:
        source = _DOWNLOADS / Path(name).name
        if not source.is_file(): continue
        target_dir = _DOWNLOADS / "Jarvis Organized" / _category(source); target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / source.name
        if target.exists(): target = target_dir / f"{source.stem}-{source.stat().st_mtime_ns}{source.suffix}"
        source.replace(target); moved.append(str(target.relative_to(_DOWNLOADS)))
    return {"moved": moved}
