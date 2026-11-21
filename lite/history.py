"""SQLite history kept separately from Full Jarvis."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


class ConversationMissing(Exception):
    pass


class ConversationChanged(Exception):
    pass


class History:
    def __init__(self, path: Path):
        self.path = path

    def connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def initialize(self) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(self.connect()) as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY,
                    conversation_id TEXT NOT NULL REFERENCES conversations(id),
                    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                    content TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS messages_conversation ON messages (conversation_id, id);
                CREATE TABLE IF NOT EXISTS message_sources (
                    message_id INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
                    sources TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS chat_settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    model TEXT NOT NULL
                );
            """)

    def selected_model(self) -> str | None:
        with closing(self.connect()) as db:
            row = db.execute("SELECT model FROM chat_settings WHERE id = 1").fetchone()
            return row["model"] if row else None

    def select_model(self, model: str | None) -> None:
        with closing(self.connect()) as db, db:
            if model is None:
                db.execute("DELETE FROM chat_settings WHERE id = 1")
            else:
                db.execute(
                    "INSERT INTO chat_settings VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET model = excluded.model",
                    (model,),
                )

    def list_conversations(self) -> list[dict]:
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(
                "SELECT id, title, updated_at FROM conversations ORDER BY updated_at DESC, id",
            )]

    def read(self, conversation_id: str, limit: int = -1) -> tuple[dict, list[dict]]:
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            conversation = db.execute(
                "SELECT id, title, updated_at FROM conversations WHERE id = ?", (conversation_id,),
            ).fetchone()
            if conversation is None:
                raise ConversationMissing
            rows = db.execute(
                """SELECT messages.id, role, content, sources FROM messages
                   LEFT JOIN message_sources ON message_sources.message_id = messages.id
                   WHERE conversation_id = ? ORDER BY messages.id DESC LIMIT ?""",
                (conversation_id, limit),
            ).fetchall()
            messages = []
            for row in reversed(rows):
                message = dict(row)
                if sources := message.pop("sources"):
                    message["sources"] = json.loads(sources)
                messages.append(message)
            return dict(conversation), messages

    def record_turn(
        self, conversation_id: str | None, last_message_id: int | None, message: str, reply: str, sources=None,
    ) -> tuple[dict, list[dict]]:
        now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if conversation_id is None:
                conversation_id = str(uuid4())
                title = " ".join(message.split())
                if len(title) > 58:
                    title = title[:57].rstrip() + "…"
                db.execute("INSERT INTO conversations VALUES (?, ?, ?)", (conversation_id, title, now))
            else:
                current = db.execute(
                    "SELECT MAX(id) FROM messages WHERE conversation_id = ?", (conversation_id,),
                ).fetchone()[0]
                if current != last_message_id:
                    raise ConversationChanged
                db.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conversation_id))

            messages = []
            for role, content in (("user", message), ("assistant", reply)):
                cursor = db.execute(
                    "INSERT INTO messages(conversation_id, role, content) VALUES (?, ?, ?)",
                    (conversation_id, role, content),
                )
                messages.append({"id": cursor.lastrowid, "role": role, "content": content})
            if sources:
                db.execute("INSERT INTO message_sources VALUES (?, ?)", (messages[-1]["id"], json.dumps(sources)))
                messages[-1]["sources"] = sources
            row = db.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
            return dict(row), messages
