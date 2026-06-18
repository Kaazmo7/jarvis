from pathlib import Path

import aiosqlite

from config import get_settings


def _db_path() -> Path:
    return Path(__file__).parent / get_settings().db_path


_MEMORY_MD_PATH = Path(__file__).parent / "memory.md"


async def init_db() -> None:
    async with aiosqlite.connect(_db_path()) as db:
        await db.executescript("""
            CREATE TABLE IF NOT EXISTS conversations (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id  TEXT NOT NULL,
                role        TEXT NOT NULL,
                content     TEXT NOT NULL,
                created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_session ON conversations(session_id);

            CREATE TABLE IF NOT EXISTS facts (
                key         TEXT PRIMARY KEY,
                value       TEXT NOT NULL,
                updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS summary (
                session_id          TEXT PRIMARY KEY,
                content             TEXT NOT NULL DEFAULT '',
                last_summarized_id  INTEGER NOT NULL DEFAULT 0,
                updated_at          TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        await db.commit()


async def get_history(session_id: str, limit: int = 20) -> list[dict]:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """
            SELECT role, content FROM (
                SELECT role, content, id FROM conversations
                WHERE session_id = ?
                ORDER BY id DESC LIMIT ?
            ) ORDER BY id ASC
            """,
            (session_id, limit),
        ) as cursor:
            rows = await cursor.fetchall()
    return [{"role": r["role"], "content": r["content"]} for r in rows]


async def get_messages_since(session_id: str, after_id: int) -> list[dict]:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, role, content FROM conversations WHERE session_id = ? AND id > ? ORDER BY id ASC",
            (session_id, after_id),
        ) as cursor:
            rows = await cursor.fetchall()
    return [{"id": r["id"], "role": r["role"], "content": r["content"]} for r in rows]


async def save_message(session_id: str, role: str, content: str) -> None:
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute(
            "INSERT INTO conversations (session_id, role, content) VALUES (?, ?, ?)",
            (session_id, role, content),
        )
        await db.commit()


async def save_fact(key: str, value: str) -> None:
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute(
            """
            INSERT INTO facts (key, value, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP
            """,
            (key, value),
        )
        await db.commit()


async def forget_fact(key: str) -> None:
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute("DELETE FROM facts WHERE key = ?", (key,))
        await db.commit()


async def get_facts() -> dict[str, str]:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT key, value FROM facts ORDER BY key") as cursor:
            rows = await cursor.fetchall()
    return {r["key"]: r["value"] for r in rows}


async def get_summary(session_id: str) -> str:
    async with aiosqlite.connect(_db_path()) as db:
        async with db.execute(
            "SELECT content FROM summary WHERE session_id = ?", (session_id,)
        ) as cursor:
            row = await cursor.fetchone()
    return row[0] if row else ""


async def get_summary_cursor(session_id: str) -> int:
    async with aiosqlite.connect(_db_path()) as db:
        async with db.execute(
            "SELECT last_summarized_id FROM summary WHERE session_id = ?", (session_id,)
        ) as cursor:
            row = await cursor.fetchone()
    return row[0] if row else 0


async def save_summary(session_id: str, content: str, last_summarized_id: int) -> None:
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute(
            """
            INSERT INTO summary (session_id, content, last_summarized_id, updated_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(session_id) DO UPDATE SET
                content = excluded.content,
                last_summarized_id = excluded.last_summarized_id,
                updated_at = CURRENT_TIMESTAMP
            """,
            (session_id, content, last_summarized_id),
        )
        await db.commit()


async def export_memory_md(session_id: str) -> None:
    facts = await get_facts()
    summary = await get_summary(session_id)
    lines = ["# Jarvis Memory", "", "## Facts"]
    if facts:
        lines.extend(f"- **{k}**: {v}" for k, v in facts.items())
    else:
        lines.append("(none yet)")
    lines += ["", "## Conversation Summary", summary or "(none yet)"]
    _MEMORY_MD_PATH.write_text("\n".join(lines), encoding="utf-8")
