"""Name Jarvis output files and keep them local."""
from dataclasses import dataclass
import os
from pathlib import Path
import re
from shutil import copyfileobj
from tempfile import gettempdir
from urllib.parse import quote

_SAVE = re.compile(
    r"\bsave\b\s+(?:(?:it|this|that)(?=$|[.!?,;]|\s+(?:as|to|in|and|for\s+me)\b)|as|to|"
    r"(?:me\s+)?(?:(?:an?|the|my|this|that)\s+)?(?!(?:time|money|effort|space)\b)(?:[\w-]+\s+){0,4}"
    r"(?:copy|excel|csv|pdf|workbook|spreadsheet|report|brief|file|chart|draft|document))\b", re.I
)
_TEMP = re.compile(
    r"\b(?:(?:do not|don['’]t|never|without)\s+(?:permanently\s+)?sav\w*|"
    r"temp(?:orary)?\s+(?:file|folder|storage)|(?:in|to)\s+(?:windows\s+)?(?:temp|tmp)\b|"
    r"keep (?:it|this) temporary)", re.I
)
_INVALID = re.compile(r'[<>:"/\\|?*`\x00-\x1f]')
_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[0-9¹²³]|LPT[0-9¹²³])", re.I)
_EXTENSIONS = {".txt", ".xlsx", ".md"}


def save_requested(instruction: str) -> bool:
    return bool(_SAVE.search(instruction)) and not _TEMP.search(instruction)


def saved_root() -> Path:
    # Documents can be redirected to a cloud-sync folder.
    local = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / ".local" / "share"))
    return local / "Jarvis Lite" / "Saved Files"


def _root(scope: str) -> Path:
    return saved_root() if scope == "saved" else Path(gettempdir()) / "Jarvis Lite"


def _stem(title: str, suffix: str) -> str:
    if title.lower().endswith(suffix):
        title = title[:-len(suffix)]
    cleaned = " ".join(_INVALID.sub(" ", title).split()).strip(" .")
    cleaned = cleaned[:80].rstrip(" .") or "Jarvis output"
    if _DEVICE.fullmatch(cleaned.partition(".")[0]):
        cleaned = "Jarvis " + cleaned
    return cleaned


@dataclass(frozen=True)
class Output:
    scope: str
    path: Path

    def public(self):
        return {"name": self.path.name, "path": str(self.path), "temporary": self.scope != "saved",
                "url": f"/api/plugins/computer-use/outputs/{self.scope}/{quote(self.path.name, safe='')}"}


def create(instruction: str, title: str, suffix: str, write) -> Output:
    if suffix not in _EXTENSIONS:
        raise ValueError("Unsupported output format.")
    scope = "saved" if save_requested(instruction) else "temporary"
    return _create(scope, title, suffix, write)


def _create(scope: str, title: str, suffix: str, write) -> Output:
    folder = _root(scope)
    folder.mkdir(parents=True, exist_ok=True)
    stem = _stem(title, suffix)
    saved_folder = _root("saved") if suffix == ".xlsx" and scope == "temporary" else None
    for number in range(1, 1000):
        name = stem if number == 1 else f"{stem} ({number})"
        path = folder / (name + suffix)
        if saved_folder and (saved_folder / path.name).exists():
            continue
        try:
            write(path)
            return Output(scope, path)
        except FileExistsError:
            continue
    raise ValueError("There are too many files with this name.")


def persist(file: Output) -> Output:
    def copy(path):
        with file.path.open("rb") as source, path.open("xb") as destination:
            copyfileobj(source, destination)
    return _create("saved", file.path.stem, file.path.suffix, copy)


def lookup(scope: str, filename: str) -> Path:
    if scope not in {"saved", "temporary"}:
        raise ValueError("Invalid output location.")
    if Path(filename).name != filename or _INVALID.search(filename) or Path(filename).suffix.lower() not in _EXTENSIONS:
        raise ValueError("Invalid output filename.")
    folder = _root(scope).resolve()
    path = (folder / filename).resolve(strict=True)
    if path.parent != folder or not path.is_file():
        raise ValueError("This output is unavailable.")
    return path


def write_text(path: Path, content: str) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as file:
        file.write(content)
