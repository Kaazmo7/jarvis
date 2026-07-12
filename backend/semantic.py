"""Milestone AB — semantic memory: recall notes/facts/documents by meaning.

Vectors live as float32 BLOBs in the `semantic_memory` table (created in
memory.init_db), keyed by `(kind, ref)` so re-indexing a note/fact/document
upserts in place. One SQLite file stays the source of truth — Milestone I
backups still cover everything, and there is no vector-DB service and no
sqlite-vec extension: at single-user scale a numpy brute-force cosine
(embeddings.rank) is ~1ms, far simpler than a native ANN index and one less
PyInstaller native-bundle to babysit.

All writes are gated by SEMANTIC_MEMORY_ENABLED and degrade to a no-op when the
embedding model is missing, so keyword search and the rest of memory are
byte-identical when the flag is off. `kind` is one of note | fact | document.
"""
import logging

import aiosqlite

import embeddings
from config import get_settings
from memory import _db_path

logger = logging.getLogger(__name__)

_MAX_TEXT = 2000  # cap stored text; one embedding per item, no chunking yet


def _enabled() -> bool:
    return get_settings().semantic_memory_enabled


async def index(kind: str, ref: str, text: str) -> None:
    """Embed and upsert one item. No-op when disabled or the embedding fails."""
    if not _enabled():
        return
    vec = await embeddings.embed(text)
    if vec is None:
        return
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute(
            """
            INSERT INTO semantic_memory (kind, ref, text, vector, updated_at)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(kind, ref) DO UPDATE SET
                text = excluded.text, vector = excluded.vector, updated_at = CURRENT_TIMESTAMP
            """,
            (kind, ref, text[:_MAX_TEXT], embeddings.to_blob(vec)),
        )
        await db.commit()


async def drop(kind: str, ref: str) -> None:
    """Remove an item's vector (e.g. a deleted note). Unconditional so cleanup
    still works if the flag was turned off after indexing."""
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute("DELETE FROM semantic_memory WHERE kind = ? AND ref = ?", (kind, ref))
        await db.commit()


async def search(query: str, kinds: list[str] | None = None, k: int = 5) -> list[dict]:
    """Top-k semantically closest items as `{kind, ref, text, score}`. Empty when
    disabled or the query can't be embedded."""
    if not _enabled():
        return []
    qvec = await embeddings.embed(query)
    if qvec is None:
        return []
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        if kinds:
            placeholders = ",".join("?" * len(kinds))
            sql = f"SELECT kind, ref, text, vector FROM semantic_memory WHERE kind IN ({placeholders})"
            args: list = list(kinds)
        else:
            sql, args = "SELECT kind, ref, text, vector FROM semantic_memory", []
        async with db.execute(sql, args) as cur:
            rows = await cur.fetchall()
    items = [((r["kind"], r["ref"], r["text"]), r["vector"]) for r in rows]
    ranked = embeddings.rank(qvec, items, k)
    return [{"kind": p[0], "ref": p[1], "text": p[2], "score": s} for p, s in ranked]


async def _existing_refs(kind: str) -> set[str]:
    async with aiosqlite.connect(_db_path()) as db:
        async with db.execute("SELECT ref FROM semantic_memory WHERE kind = ?", (kind,)) as cur:
            return {r[0] for r in await cur.fetchall()}


async def backfill() -> int:
    """Index notes and facts not yet in the store — a one-time catch-up when the
    flag is first enabled. Idempotent: already-indexed refs are skipped, so later
    startups embed nothing. Returns the number of items indexed this run."""
    if not _enabled():
        return 0
    import memory

    indexed = 0
    have_facts = await _existing_refs("fact")
    for key, value in (await memory.get_facts()).items():
        if key not in have_facts:
            await index("fact", key, f"{key}: {value}")
            indexed += 1
    have_notes = await _existing_refs("note")
    for note in await memory.list_notes():
        title = note["title"]
        if title not in have_notes:
            body = await memory.read_note(title) or ""
            await index("note", title, f"{title}\n{body}")
            indexed += 1
    return indexed


_KIND_LABEL = {"note": "Note", "fact": "Fact", "document": "Document"}


async def recall_memory(query: str) -> str:
    """Agent tool — semantic recall across saved notes, facts, and read documents."""
    if not _enabled():
        return "Semantic memory is off. Enable it in Settings (and pull the embedding model) to recall by meaning."
    hits = await search(query, k=5)
    if not hits:
        return "Nothing relevant found in your notes, facts, or documents."
    lines = []
    for h in hits:
        label = _KIND_LABEL.get(h["kind"], h["kind"])
        snippet = " ".join(h["text"][:200].split())
        lines.append(f"[{label}: {h['ref']}] {snippet}")
    return "\n".join(lines)
