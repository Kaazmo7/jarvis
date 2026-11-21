"""Bundled plugin catalog and opt-in local storage."""
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


PLUGIN_PACKAGES = Path(__file__).with_name("plugin_packages")
NOTE_SEARCH_LIMIT = 5


@dataclass(frozen=True)
class PluginDefinition:
    id: str
    name: str
    description: str
    kind: str
    entry_label: str | None = None
    entries_label: str | None = None
    content_label: str | None = None
    mention: str | None = None
    # Connector mentions: display name -> source key served by the plugin's own routes.
    mentions: dict[str, str] | None = None


def load_catalog(root: Path = PLUGIN_PACKAGES) -> dict[str, PluginDefinition]:
    """Read manifests from the application bundle, without executing plugin code."""
    if not root.is_dir():
        raise RuntimeError(f"Bundled plugin folder is missing: {root}")
    catalog: dict[str, PluginDefinition] = {}
    for path in sorted(root.glob("*/manifest.json")):
        if path.is_symlink() or path.parent.is_symlink():
            continue
        try:
            definition = PluginDefinition(**json.loads(path.read_text(encoding="utf-8")))
            fields = (definition.id, definition.name, definition.description, definition.kind)
            if any(not isinstance(value, str) or not value.strip() for value in fields):
                raise ValueError("Plugin id, name, description and kind are required.")
            if not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", definition.id):
                raise ValueError("Plugin id must be a lowercase slug.")
            if path.parent.name not in {definition.id, definition.id.replace("-", "_")}:
                raise ValueError("The plugin folder must match its id.")
            if definition.kind not in {"entries", "connector"}:
                raise ValueError("Unknown plugin kind.")
            labels = (definition.entry_label, definition.entries_label, definition.content_label)
            if definition.kind == "entries" and not all(labels):
                raise ValueError("An entries plugin needs all entry labels.")
            if any(value is not None and (not isinstance(value, str) or not value.strip())
                   for value in (*labels, definition.mention)):
                raise ValueError("Entry labels and mentions must be nonempty text.")
            if definition.mentions is not None and (
                not isinstance(definition.mentions, dict) or not definition.mentions
                or not all(isinstance(name, str) and re.fullmatch(r"[A-Za-z][\w-]{0,31}", name)
                           and isinstance(source, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,31}", source)
                           for name, source in definition.mentions.items())
            ):
                raise ValueError("Mentions must map names to source keys.")
            if definition.id in catalog:
                raise ValueError("Duplicate plugin id.")
        except (OSError, TypeError, ValueError) as error:
            raise RuntimeError(f"Invalid bundled plugin manifest: {path}") from error
        catalog[definition.id] = definition
    return catalog


class UnknownPlugin(Exception):
    pass


class PluginDisabled(Exception):
    pass


class EntryMissing(Exception):
    pass


class NoteChanged(Exception):
    pass


def _entry_view(plugin_id: str, row: sqlite3.Row) -> dict:
    entry = dict(row)
    if plugin_id == "notes":
        # Bind a user's approval to the exact note fields they could preview.
        snapshot = json.dumps([entry["id"], entry["title"], entry["content"]], ensure_ascii=False)
        entry["version"] = hashlib.sha256(snapshot.encode("utf-8")).hexdigest()
    return entry


class PluginStore:
    def __init__(self, path: Path, *, voice_default: bool = False):
        self.path = path
        self.catalog = load_catalog()
        self.voice_default = voice_default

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

    def _definition(self, plugin_id: str) -> PluginDefinition:
        if plugin_id not in self.catalog:
            raise UnknownPlugin
        return self.catalog[plugin_id]

    @staticmethod
    def _descriptor(definition: PluginDefinition, enabled: bool) -> dict:
        base = f"/api/plugins/{definition.id}"
        if definition.mention:
            mentions = [{"name": definition.mention, "source": definition.id, "search": f"{base}/search"}]
        else:
            mentions = [
                {"name": name, "source": source, "search": f"{base}/mentions/{source}/search"}
                for name, source in (definition.mentions or {}).items()
            ]
        return {**asdict(definition), "mentions": mentions, "enabled": enabled}

    def list_plugins(self):
        with closing(self.connect()) as db:
            enabled = {row["id"]: bool(row["enabled"]) for row in db.execute("SELECT id, enabled FROM plugin_state")}
        definitions = sorted(self.catalog.values(), key=lambda definition: definition.kind != "entries")
        return [
            self._descriptor(definition, enabled.get(definition.id, definition.id == "voice" and self.voice_default))
            for definition in definitions
        ]

    def set_enabled(self, plugin_id, enabled):
        definition = self._definition(plugin_id)
        with closing(self.connect()) as db, db:
            db.execute(
                "INSERT INTO plugin_state VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET enabled = excluded.enabled",
                (plugin_id, int(enabled)),
            )
        return self._descriptor(definition, enabled)

    def _is_enabled(self, db: sqlite3.Connection, plugin_id: str) -> bool:
        row = db.execute("SELECT enabled FROM plugin_state WHERE id = ?", (plugin_id,)).fetchone()
        return bool(row["enabled"]) if row is not None else plugin_id == "voice" and self.voice_default

    def is_enabled(self, plugin_id: str) -> bool:
        self._definition(plugin_id)
        with closing(self.connect()) as db:
            return self._is_enabled(db, plugin_id)

    def _require_entries(self, db: sqlite3.Connection, plugin_id: str) -> None:
        if self._definition(plugin_id).kind != "entries":
            raise UnknownPlugin
        if not self._is_enabled(db, plugin_id):
            raise PluginDisabled

    def list_entries(self, plugin_id):
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            self._require_entries(db, plugin_id)
            entries = db.execute(
                "SELECT id, title, content, created_at, updated_at FROM plugin_entries WHERE plugin_id = ? "
                "ORDER BY updated_at DESC, id",
                (plugin_id,),
            )
            return [_entry_view(plugin_id, row) for row in entries]

    def search_notes(self, query: str) -> list[dict]:
        normalized = query.strip().casefold()
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            self._require_entries(db, "notes")
            db.create_function("casefold", 1, str.casefold, deterministic=True)
            rows = db.execute(
                """SELECT id, title, content, created_at, updated_at
                   FROM plugin_entries
                   WHERE plugin_id = 'notes' AND instr(casefold(title), ?) > 0
                   ORDER BY (casefold(title) = ?) DESC, (instr(casefold(title), ?) = 1) DESC,
                            updated_at DESC, id
                   LIMIT ?""",
                (normalized, normalized, normalized, NOTE_SEARCH_LIMIT),
            )
            return [_entry_view("notes", row) for row in rows]

    def approved_note(self, entry_id: str, version: str) -> dict:
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            self._require_entries(db, "notes")
            entry = self._entry(db, "notes", entry_id)
            if entry["version"] != version:
                raise NoteChanged
            return entry

    @staticmethod
    def _entry(db, plugin_id, entry_id):
        row = db.execute(
            "SELECT id, title, content, created_at, updated_at FROM plugin_entries WHERE plugin_id = ? AND id = ?",
            (plugin_id, entry_id),
        ).fetchone()
        if row is None:
            raise EntryMissing
        return _entry_view(plugin_id, row)

    def create_entry(self, plugin_id, title, content):
        entry_id = str(uuid4())
        now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._require_entries(db, plugin_id)
            db.execute("INSERT INTO plugin_entries VALUES (?, ?, ?, ?, ?, ?)", (entry_id, plugin_id, title, content, now, now))
            return self._entry(db, plugin_id, entry_id)

    def update_entry(self, plugin_id, entry_id, title, content):
        now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._require_entries(db, plugin_id)
            db.execute(
                "UPDATE plugin_entries SET title = ?, content = ?, updated_at = ? WHERE plugin_id = ? AND id = ?",
                (title, content, now, plugin_id, entry_id),
            )
            return self._entry(db, plugin_id, entry_id)

    def delete_entry(self, plugin_id, entry_id):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._require_entries(db, plugin_id)
            deleted = db.execute("DELETE FROM plugin_entries WHERE plugin_id = ? AND id = ?", (plugin_id, entry_id))
            if not deleted.rowcount:
                raise EntryMissing
