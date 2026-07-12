import asyncio
import re
from pathlib import Path

_MAX_READ_CHARS = 8000
_MAX_FILE_SIZE = 1_000_000  # skip files > 1 MB during search
_MAX_RESULTS = 10
_MAX_SNIPPETS_PER_FILE = 3

_SEARCHABLE_EXTENSIONS = {
    ".txt", ".md", ".py", ".js", ".ts", ".json", ".yaml", ".yml",
    ".csv", ".log", ".xml", ".html", ".rst", ".toml", ".ini", ".cfg",
    ".java", ".c", ".cpp", ".h", ".go", ".rb", ".sh", ".ps1",
}

_SKIP_DIRS = {".venv", "venv", ".git", "node_modules", "__pycache__", ".tox", "dist", "build"}


def _search_files_sync(query: str, directory: str) -> str:
    root = Path(directory)
    if not root.exists() or not root.is_dir():
        return f"Directory not found: {directory}"

    pattern = re.compile(re.escape(query), re.IGNORECASE)
    results = []
    files_searched = 0

    for path in root.rglob("*"):
        if any(part in _SKIP_DIRS for part in path.parts):
            continue
        if not path.is_file() or path.suffix.lower() not in _SEARCHABLE_EXTENSIONS:
            continue
        try:
            if path.stat().st_size > _MAX_FILE_SIZE:
                continue
        except OSError:
            continue
        files_searched += 1
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue

        snippets = []
        for i, line in enumerate(text.splitlines(), 1):
            if pattern.search(line):
                snippets.append(f"  L{i}: {line.strip()[:120]}")
                if len(snippets) >= _MAX_SNIPPETS_PER_FILE:
                    break

        if snippets:
            results.append(str(path) + "\n" + "\n".join(snippets))
            if len(results) >= _MAX_RESULTS:
                break

    if not results:
        return f"No matches for '{query}' in {directory} ({files_searched} files searched)."
    return (
        f"Found in {len(results)} file(s) ({files_searched} searched):\n\n"
        + "\n\n".join(results)
    )


def _read_document_sync(path: str) -> str:
    p = Path(path)
    if not p.exists():
        return f"File not found: {path}"
    if not p.is_file():
        return f"Not a file: {path}"

    if p.suffix.lower() == ".pdf":
        import pypdf
        reader = pypdf.PdfReader(str(p))
        pages = [page.extract_text() or "" for page in reader.pages]
        text = "\n\n".join(pages)
    else:
        text = p.read_text(encoding="utf-8", errors="replace")

    if len(text) > _MAX_READ_CHARS:
        return text[:_MAX_READ_CHARS] + "\n[truncated]"
    return text or "(no text content extracted)"


async def search_files(query: str, directory: str | None = None) -> str:
    if directory is None:
        from config import get_settings
        directory = get_settings().file_search_root
    return await asyncio.to_thread(_search_files_sync, query, directory)


async def read_document(path: str) -> str:
    text = await asyncio.to_thread(_read_document_sync, path)
    # Milestone AB — index what we read so it's later recallable by meaning.
    # Flag-guarded so the off path is unchanged; index() itself no-ops on failure.
    from config import get_settings

    if get_settings().semantic_memory_enabled and not text.startswith(("File not found", "Not a file")):
        import semantic

        await semantic.index("document", path, text)
    return text
