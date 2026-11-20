"""Owner-reviewed file organization for the local Downloads folder."""
import os
import stat
from pathlib import Path
from threading import Lock
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth import get_current_user

router = APIRouter(prefix="/organizer", tags=["organizer"])
_DOWNLOADS = Path.home() / "Downloads"
_MAX_FILES = 80
_APPLY_LOCK = Lock()
_GROUPS = {
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".md"},
    "Images": {".png", ".jpg", ".jpeg", ".webp", ".gif"},
    "Archives": {".zip", ".rar", ".7z"},
    "Installers": {".exe", ".msi", ".dmg", ".deb"},
}


def _category(path: Path) -> str:
    return next((name for name, suffixes in _GROUPS.items() if path.suffix.lower() in suffixes), "Other")


def _file_version(info: os.stat_result) -> str:
    return f"{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}:{info.st_ctime_ns}"


def _plan() -> list[dict]:
    candidates = []
    try:
        entries = list(_DOWNLOADS.iterdir())
    except FileNotFoundError:
        return []

    for path in entries:
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISREG(info.st_mode):
            candidates.append((info.st_mtime_ns, path, info))

    candidates.sort(key=lambda entry: entry[0], reverse=True)
    return [
        {"name": path.name, "category": _category(path), "size": info.st_size, "version": _file_version(info)}
        for _, path, info in candidates[:_MAX_FILES]
    ]


def _move_without_overwriting(source: Path, target: Path) -> None:
    if os.name == "nt":
        # Windows rename fails atomically if the destination exists.
        source.rename(target)
        return

    # POSIX rename can replace an existing file. Link first to reserve the
    # destination atomically, then remove the original only after it exists.
    os.link(source, target, follow_symlinks=False)
    try:
        source.unlink()
    except OSError as error:
        raise OSError(f"A copy was saved as {target.name}, but the original could not be removed.") from error


def _organize(name: str, version: str | None) -> Path:
    if not name or Path(name).name != name or name in {".", ".."}:
        raise ValueError("Invalid filename.")

    source = _DOWNLOADS / name
    info = source.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("This entry is not a regular file.")
    if version is not None and version != _file_version(info):
        raise ValueError("The file changed since review. Review it again before moving it.")

    relative_dir = Path("Jarvis Organized") / _category(source)
    target_dir = _DOWNLOADS / relative_dir
    if target_dir.resolve() != _DOWNLOADS.resolve() / relative_dir:
        raise ValueError("The destination folder was redirected.")

    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / name
    try:
        _move_without_overwriting(source, target)
    except FileExistsError:
        target = target_dir / f"{source.stem}-{info.st_mtime_ns}{source.suffix}"
        _move_without_overwriting(source, target)
    return target


class ApplyRequest(BaseModel):
    names: list[str]
    versions: dict[str, str] | None = None


@router.get("/plan")
def plan(_user: Annotated[str, Depends(get_current_user)]):
    try:
        return {"files": _plan()}
    except OSError as error:
        raise HTTPException(409, "Could not read the Downloads folder.") from error


@router.post("/apply")
def apply(body: ApplyRequest, _user: Annotated[str, Depends(get_current_user)]):
    moved = []
    failed = []
    with _APPLY_LOCK:
        for name in dict.fromkeys(body.names[:_MAX_FILES]):
            try:
                if body.versions is not None and name not in body.versions:
                    raise ValueError("This file was not in the reviewed list.")
                version = None if body.versions is None else body.versions[name]
                target = _organize(name, version)
                moved.append(str(target.relative_to(_DOWNLOADS)))
            except FileExistsError:
                failed.append({"name": name, "reason": "An organized file already has this name."})
            except FileNotFoundError:
                failed.append({"name": name, "reason": "The file is no longer available."})
            except (OSError, ValueError) as error:
                reason = error.strerror if isinstance(error, OSError) else None
                failed.append({"name": name, "reason": reason or str(error)})
    return {"moved": moved, "failed": failed}
