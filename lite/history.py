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


class FolderMissing(Exception):
    pass


CONVERSATION_COLUMNS = "id, title, updated_at, folder_id, archived_at"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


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
                CREATE TABLE IF NOT EXISTS custom_models (
                    model TEXT PRIMARY KEY,
                    added_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS folders (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
            """)
            # Databases from before folders and archiving gain the columns in place.
            columns = {row["name"] for row in db.execute("PRAGMA table_info(conversations)")}
            with db:
                if "folder_id" not in columns:
                    db.execute("ALTER TABLE conversations ADD COLUMN folder_id TEXT REFERENCES folders(id) ON DELETE SET NULL")
                if "archived_at" not in columns:
                    db.execute("ALTER TABLE conversations ADD COLUMN archived_at TEXT")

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

    def custom_models(self) -> list[str]:
        with closing(self.connect()) as db:
            return [row["model"] for row in db.execute("SELECT model FROM custom_models ORDER BY added_at, model")]

    def add_custom_model(self, model: str, limit: int) -> bool:
        """Saves a model ID for the picker; False when the list is already full."""
        with closing(self.connect()) as db, db:
            if db.execute("SELECT 1 FROM custom_models WHERE model = ?", (model,)).fetchone():
                return True
            if db.execute("SELECT COUNT(*) FROM custom_models").fetchone()[0] >= limit:
                return False
            db.execute("INSERT INTO custom_models VALUES (?, ?)", (model, _now()))
            return True

    def remove_custom_model(self, model: str) -> None:
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM custom_models WHERE model = ?", (model,))

    def list_conversations(self, archived: bool = False) -> list[dict]:
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(
                f"SELECT {CONVERSATION_COLUMNS} FROM conversations WHERE (archived_at IS NOT NULL) = ? "
                "ORDER BY updated_at DESC, id",
                (archived,),
            )]

    def update_conversation(self, conversation_id: str, **changes) -> dict:
        """Apply `archived` (bool) and/or `folder_id` (str | None) to one chat."""
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)).fetchone() is None:
                raise ConversationMissing
            if "folder_id" in changes:
                folder_id = changes["folder_id"]
                if folder_id is not None and db.execute("SELECT 1 FROM folders WHERE id = ?", (folder_id,)).fetchone() is None:
                    raise FolderMissing
                db.execute("UPDATE conversations SET folder_id = ? WHERE id = ?", (folder_id, conversation_id))
            if "archived" in changes:
                db.execute(
                    "UPDATE conversations SET archived_at = ? WHERE id = ?",
                    (_now() if changes["archived"] else None, conversation_id),
                )
            return dict(db.execute(
                f"SELECT {CONVERSATION_COLUMNS} FROM conversations WHERE id = ?", (conversation_id,),
            ).fetchone())

    def delete_conversation(self, conversation_id: str) -> None:
        """Permanently remove a chat with its messages and their sources."""
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "DELETE FROM message_sources WHERE message_id IN (SELECT id FROM messages WHERE conversation_id = ?)",
                (conversation_id,),
            )
            db.execute("DELETE FROM messages WHERE conversation_id = ?", (conversation_id,))
            if db.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,)).rowcount == 0:
                raise ConversationMissing

    def list_folders(self) -> list[dict]:
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(
                "SELECT id, name, created_at FROM folders ORDER BY name COLLATE NOCASE, created_at",
            )]

    def create_folder(self, name: str) -> dict:
        folder = {"id": str(uuid4()), "name": name, "created_at": _now()}
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO folders VALUES (:id, :name, :created_at)", folder)
        return folder

    def rename_folder(self, folder_id: str, name: str) -> dict:
        with closing(self.connect()) as db, db:
            if db.execute("UPDATE folders SET name = ? WHERE id = ?", (name, folder_id)).rowcount == 0:
                raise FolderMissing
            return dict(db.execute("SELECT id, name, created_at FROM folders WHERE id = ?", (folder_id,)).fetchone())

    def delete_folder(self, folder_id: str) -> None:
        """Remove a folder; its chats go back to Recents."""
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE conversations SET folder_id = NULL WHERE folder_id = ?", (folder_id,))
            if db.execute("DELETE FROM folders WHERE id = ?", (folder_id,)).rowcount == 0:
                raise FolderMissing

    def read(self, conversation_id: str, limit: int = -1) -> tuple[dict, list[dict]]:
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            conversation = db.execute(
                f"SELECT {CONVERSATION_COLUMNS} FROM conversations WHERE id = ?", (conversation_id,),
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
        now = _now()
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if conversation_id is None:
                conversation_id = str(uuid4())
                title = " ".join(message.split())
                if len(title) > 58:
                    title = title[:57].rstrip() + "…"
                db.execute(
                    "INSERT INTO conversations(id, title, updated_at) VALUES (?, ?, ?)", (conversation_id, title, now),
                )
            else:
                current = db.execute(
                    "SELECT MAX(id) FROM messages WHERE conversation_id = ?", (conversation_id,),
                ).fetchone()[0]
                if current != last_message_id:
                    raise ConversationChanged
                # Continuing an archived chat brings it back to Recents.
                db.execute(
                    "UPDATE conversations SET updated_at = ?, archived_at = NULL WHERE id = ?", (now, conversation_id),
                )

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
            row = db.execute(f"SELECT {CONVERSATION_COLUMNS} FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
            return dict(row), messages
