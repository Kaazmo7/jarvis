"""Milestone AB — semantic memory (embeddings + brute-force vector recall).

Model-free: embeddings.embed is faked (no Ollama), so these assert the plumbing —
cosine ranking, the flag-gated index/search/drop, note/fact write hooks, backfill
idempotence, and recall formatting. The live embedding quality is out of scope
(that's the nomic-embed-text pull + the AB verify).
"""
import aiosqlite
import pytest

import config
import embeddings
import memory
import semantic


# --- pure cosine ranking -----------------------------------------------------


def test_rank_orders_by_cosine():
    q = [1.0, 0.0, 0.0]
    items = [
        ("far", embeddings.to_blob([0.0, 1.0, 0.0])),
        ("near", embeddings.to_blob([0.9, 0.1, 0.0])),
    ]
    ranked = semantic.embeddings.rank(q, items, k=5)
    assert [p for p, _ in ranked] == ["near", "far"]
    assert ranked[0][1] > ranked[1][1]


def test_rank_skips_mismatched_dims_and_zero_query():
    q = [1.0, 0.0, 0.0]
    items = [("ok", embeddings.to_blob([1.0, 0.0, 0.0])), ("wrongdim", embeddings.to_blob([1.0, 0.0]))]
    ranked = embeddings.rank(q, items, k=5)
    assert [p for p, _ in ranked] == ["ok"]  # wrong-dim skipped, not crashed
    assert embeddings.rank([0.0, 0.0, 0.0], items, k=5) == []  # zero query -> nothing


def test_blob_roundtrip():
    vec = [0.5, -1.25, 3.0]
    assert list(embeddings.from_blob(embeddings.to_blob(vec))) == pytest.approx(vec)


# --- fixtures ----------------------------------------------------------------


@pytest.fixture
def fake_embed(monkeypatch):
    mapping: dict[str, list[float]] = {}

    async def _embed(text):
        if not text or not text.strip():
            return None
        for key, vec in mapping.items():
            if key in text:
                return vec
        h = sum(ord(c) for c in text)  # deterministic default so any text indexes
        return [1.0, (h % 7) / 7.0, (h % 3) / 3.0]

    monkeypatch.setattr(embeddings, "embed", _embed)
    return mapping


def _enable(monkeypatch):
    # each module bound its own `get_settings` at import (from config import ...),
    # so patch every reader of the flag: memory (write hooks) and semantic.
    s = config.get_settings().model_copy(update={"semantic_memory_enabled": True})
    monkeypatch.setattr(config, "get_settings", lambda: s)
    monkeypatch.setattr(memory, "get_settings", lambda: s)
    monkeypatch.setattr(semantic, "get_settings", lambda: s)


async def _rows(kind=None):
    async with aiosqlite.connect(memory._db_path()) as db:
        db.row_factory = aiosqlite.Row
        sql = "SELECT kind, ref FROM semantic_memory"
        args: list = []
        if kind:
            sql += " WHERE kind = ?"
            args = [kind]
        async with db.execute(sql, args) as cur:
            return [(r["kind"], r["ref"]) for r in await cur.fetchall()]


# --- index / search / drop ---------------------------------------------------


async def test_index_and_search(fake_embed, monkeypatch):
    await memory.init_db()
    _enable(monkeypatch)
    fake_embed.update({"cat": [1.0, 0.0, 0.0], "dog": [0.0, 1.0, 0.0], "feline": [0.9, 0.1, 0.0]})

    await semantic.index("note", "cat-note", "a cat sleeps")
    await semantic.index("fact", "dog-fact", "dogs bark")

    hits = await semantic.search("a feline animal", k=5)
    assert hits[0]["ref"] == "cat-note" and hits[0]["kind"] == "note"


async def test_disabled_index_is_noop(fake_embed):
    await memory.init_db()  # flag off (isolated default)
    await semantic.index("note", "x", "anything")
    assert await _rows() == []
    assert await semantic.search("anything") == []


async def test_drop_removes(fake_embed, monkeypatch):
    await memory.init_db()
    _enable(monkeypatch)
    await semantic.index("note", "gone", "to be deleted")
    assert await _rows("note") == [("note", "gone")]
    await semantic.drop("note", "gone")
    assert await _rows("note") == []


# --- write hooks on memory ---------------------------------------------------


async def test_note_and_fact_writes_index_when_enabled(fake_embed, monkeypatch):
    await memory.init_db()
    _enable(monkeypatch)
    await memory.create_note("groceries", "buy cat food")
    await memory.save_fact("user_name", "Alice")
    assert set(await _rows()) == {("note", "groceries"), ("fact", "user_name")}

    await memory.delete_note("groceries")
    await memory.forget_fact("user_name")
    assert await _rows() == []


async def test_note_write_is_noop_when_disabled(fake_embed):
    await memory.init_db()  # flag off
    await memory.create_note("groceries", "buy cat food")
    assert await _rows() == []


# --- backfill ----------------------------------------------------------------


async def test_backfill_is_idempotent(fake_embed, monkeypatch):
    await memory.init_db()
    # saved while semantic memory was OFF -> not indexed
    await memory.save_fact("city", "Portland")
    await memory.create_note("todo", "water the plants")
    assert await _rows() == []

    _enable(monkeypatch)
    assert await semantic.backfill() == 2  # catches up both
    assert set(await _rows()) == {("fact", "city"), ("note", "todo")}
    assert await semantic.backfill() == 0  # already indexed -> nothing to do


# --- recall tool -------------------------------------------------------------


async def test_recall_memory_formats_hits(fake_embed, monkeypatch):
    await memory.init_db()
    _enable(monkeypatch)
    fake_embed.update({"keys": [1.0, 0.0, 0.0], "where": [1.0, 0.0, 0.0]})
    await semantic.index("note", "spare-keys", "the spare keys are in the blue drawer")
    out = await semantic.recall_memory("where are my keys")
    assert "[Note: spare-keys]" in out


async def test_recall_memory_disabled_message(fake_embed):
    await memory.init_db()  # flag off
    out = await semantic.recall_memory("anything")
    assert "off" in out.lower()
