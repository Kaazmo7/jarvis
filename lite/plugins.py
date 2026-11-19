"""Built-in, opt-in tools that store their entries on this device."""
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


PLUGINS = {
    "notes": ("Notes", "Save and organize snippets to use when you need them."),
    "templates": ("Prompt Templates", "Keep reusable prompts ready to add to a chat draft."),
}


class UnknownPlugin(Exception):
    pass


class PluginDisabled(Exception):
    pass


class EntryMissing(Exception):
    pass


class PluginStore:
    def __init__(self, path: Path):
        self.path = path

    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS plugin_state (
                    id TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1))
                );
                CREATE TABLE IF NOT EXISTS plugin_entries (
                    id TEXT PRIMARY KEY,
                    plugin_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS plugin_entries_recent ON plugin_entries (plugin_id, updated_at DESC);
            """)

    @staticmethod
    def _definition(plugin_id):
        if plugin_id not in PLUGINS:
            raise UnknownPlugin
        return PLUGINS[plugin_id]

    @staticmethod
    def _descriptor(plugin_id, definition, enabled):
        name, description = definition
        return {"id": plugin_id, "name": name, "description": description, "enabled": enabled}

    def list_plugins(self):
        with closing(self.connect()) as db:
            enabled = {row["id"] for row in db.execute("SELECT id FROM plugin_state WHERE enabled = 1")}
        return [self._descriptor(plugin_id, definition, plugin_id in enabled) for plugin_id, definition in PLUGINS.items()]

    def set_enabled(self, plugin_id, enabled):
        definition = self._definition(plugin_id)
        with closing(self.connect()) as db, db:
            db.execute(
                "INSERT INTO plugin_state VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET enabled = excluded.enabled",
                (plugin_id, int(enabled)),
            )
        return self._descriptor(plugin_id, definition, enabled)

    def _require_enabled(self, db, plugin_id):
        self._definition(plugin_id)
        row = db.execute("SELECT enabled FROM plugin_state WHERE id = ?", (plugin_id,)).fetchone()
        if row is None or not row["enabled"]:
            raise PluginDisabled

    def list_entries(self, plugin_id):
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            self._require_enabled(db, plugin_id)
            entries = db.execute(
                "SELECT id, title, content, created_at, updated_at FROM plugin_entries WHERE plugin_id = ? "
                "ORDER BY updated_at DESC, id",
                (plugin_id,),
            )
            return [dict(row) for row in entries]

    @staticmethod
    def _entry(db, plugin_id, entry_id):
        row = db.execute(
            "SELECT id, title, content, created_at, updated_at FROM plugin_entries WHERE plugin_id = ? AND id = ?",
            (plugin_id, entry_id),
        ).fetchone()
        if row is None:
            raise EntryMissing
        return dict(row)

    def create_entry(self, plugin_id, title, content):
        entry_id = str(uuid4())
        now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._require_enabled(db, plugin_id)
            db.execute("INSERT INTO plugin_entries VALUES (?, ?, ?, ?, ?, ?)", (entry_id, plugin_id, title, content, now, now))
            return self._entry(db, plugin_id, entry_id)

    def update_entry(self, plugin_id, entry_id, title, content):
        now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._require_enabled(db, plugin_id)
            db.execute(
                "UPDATE plugin_entries SET title = ?, content = ?, updated_at = ? WHERE plugin_id = ? AND id = ?",
                (title, content, now, plugin_id, entry_id),
            )
            return self._entry(db, plugin_id, entry_id)

    def delete_entry(self, plugin_id, entry_id):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._require_enabled(db, plugin_id)
            deleted = db.execute("DELETE FROM plugin_entries WHERE plugin_id = ? AND id = ?", (plugin_id, entry_id))
            if not deleted.rowcount:
                raise EntryMissing
