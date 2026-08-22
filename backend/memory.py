import json
from datetime import datetime
import re
from pathlib import Path

import aiosqlite

from config import get_settings, install_root


def _db_path() -> Path:
    # Under a frozen build __file__ is an ephemeral temp dir (the DB would vanish
    # on exit), so resolve against install_root() (~/.jarvis) — the DB must
    # persist and exist for any user. Dev is unchanged: install_root()/backend is
    # this file's directory. An absolute db_path (tests) overrides the join.
    p = install_root() / "backend" / get_settings().db_path
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


async def _semantic_index(kind: str, ref: str, text: str) -> None:
    """Milestone AB — keep the vector store in sync with a note/fact write. Flag-
    guarded here so the off path imports nothing and stays byte-identical."""
    if get_settings().semantic_memory_enabled:
        import semantic

        await semantic.index(kind, ref, text)


async def _semantic_drop(kind: str, ref: str) -> None:
    if get_settings().semantic_memory_enabled:
        import semantic

        await semantic.drop(kind, ref)


_MEMORY_MD_PATH = Path(__file__).parent / "memory.md"

# Milestone I — scheduled DB backups.
_BACKUP_TS_FORMAT = "jarvis-%Y%m%d-%H%M%S.db"


def resolve_backup_dir(settings) -> Path:
    """Single source of truth for where snapshots live — used by both the
    lifespan loop and the manage_backups.py CLI so they never drift."""
    return Path(settings.backup_dir) if settings.backup_dir else Path(__file__).parent / "backups"


async def backup_db(backup_dir: Path, keep: int) -> Path:
    """Write a consistent, compacted snapshot of the live DB via VACUUM INTO
    (no torn-file risk, unlike a plain copy) and prune all but the newest
    `keep` snapshots. Returns the snapshot path."""
    backup_dir.mkdir(parents=True, exist_ok=True)
    dest = backup_dir / datetime.now().strftime(_BACKUP_TS_FORMAT)
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute("VACUUM INTO ?", (str(dest),))
    # Timestamped names sort chronologically — drop everything before the tail.
    snaps = sorted(backup_dir.glob("jarvis-*.db"))
    for old in snaps[:-keep]:
        old.unlink()
    return dest


async def init_db() -> None:
    async with aiosqlite.connect(_db_path()) as db:
        await db.executescript("""
            -- Milestone BG — parent_id is explicit message lineage: each message
            -- points at the message it follows (NULL = conversation root). A
            -- retry/edit attaches a sibling under the same parent instead of
            -- overwriting; the visible transcript is the parent chain from the
            -- session's active_leaf_id, ordered by id (parents are always older).
            CREATE TABLE IF NOT EXISTS conversations (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id  TEXT NOT NULL,
                role        TEXT NOT NULL,
                content     TEXT NOT NULL,
                parent_id   INTEGER,
                created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_session ON conversations(session_id);

            CREATE TABLE IF NOT EXISTS facts (
                key         TEXT PRIMARY KEY,
                value       TEXT NOT NULL,
                pinned      BOOLEAN NOT NULL DEFAULT 0,
                updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS summary (
                session_id          TEXT PRIMARY KEY,
                content             TEXT NOT NULL DEFAULT '',
                last_summarized_id  INTEGER NOT NULL DEFAULT 0,
                updated_at          TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS reminders (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                message     TEXT NOT NULL,
                fire_at     TIMESTAMP NOT NULL,
                delivered   BOOLEAN NOT NULL DEFAULT 0,
                condition   TEXT NOT NULL DEFAULT '',
                created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS tasks (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                title        TEXT NOT NULL,
                description  TEXT NOT NULL DEFAULT '',
                status       TEXT NOT NULL DEFAULT 'pending',
                created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                completed_at TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS notes (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                title      TEXT NOT NULL,
                body       TEXT NOT NULL DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_notes_title ON notes(title);

            CREATE TABLE IF NOT EXISTS contacts (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                name         TEXT NOT NULL,
                email        TEXT NOT NULL DEFAULT '',
                phone        TEXT NOT NULL DEFAULT '',
                relationship TEXT NOT NULL DEFAULT '',
                notes        TEXT NOT NULL DEFAULT '',
                created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_contacts_name ON contacts(name);

            CREATE TABLE IF NOT EXISTS briefings (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                content     TEXT NOT NULL,
                delivered   BOOLEAN NOT NULL DEFAULT 0,
                created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS transactions (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                date        TEXT NOT NULL,
                description TEXT NOT NULL,
                amount      REAL NOT NULL,
                category    TEXT NOT NULL DEFAULT 'other',
                created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS task_results (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                goal        TEXT NOT NULL,
                content     TEXT NOT NULL,
                status      TEXT NOT NULL DEFAULT 'success',
                delivered   BOOLEAN NOT NULL DEFAULT 0,
                created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            -- Milestone AY persistent activity inbox.
            CREATE TABLE IF NOT EXISTS activity_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                title TEXT NOT NULL,
                body TEXT NOT NULL DEFAULT '',
                severity TEXT NOT NULL DEFAULT 'info',
                source_key TEXT NOT NULL UNIQUE,
                read_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_activity_created
                ON activity_items(created_at DESC, id DESC);

            CREATE TABLE IF NOT EXISTS device_tokens (
                id          TEXT PRIMARY KEY,   -- jti; presence = valid, delete = revoke
                name        TEXT NOT NULL,
                created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS audit_log (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                tool        TEXT NOT NULL,
                origin      TEXT NOT NULL DEFAULT 'local',   -- local | remote | device | background
                status      TEXT NOT NULL DEFAULT 'ran',     -- ran | blocked-remote | denied
                detail      TEXT NOT NULL DEFAULT '',        -- human summary, NEVER raw secret args
                session_id  TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS sleep_state (
                key    TEXT PRIMARY KEY,   -- Milestone AF cursors (e.g. extraction_cursor)
                value  TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS scheduled_tasks (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                prompt       TEXT NOT NULL,
                schedule     TEXT NOT NULL,   -- daily@HH:MM | weekly@day@HH:MM
                next_run_at  TEXT NOT NULL,   -- local ISO, the reminders.fire_at convention
                enabled      BOOLEAN NOT NULL DEFAULT 1,
                created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            -- Milestone AO — per-completion telemetry. One row per
            -- litellm.acompletion call routed through llm.py: latency, token
            -- usage, and whether the call needed a transient retry. Rides
            -- Milestone I's backups free.
            CREATE TABLE IF NOT EXISTS llm_metrics (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at        TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                context           TEXT NOT NULL,
                model             TEXT NOT NULL DEFAULT '',
                latency_ms        INTEGER NOT NULL,
                prompt_tokens     INTEGER,
                completion_tokens INTEGER,
                retried           INTEGER NOT NULL DEFAULT 0
            );

            -- Milestone AL — webhook ingress. Each row is a named hook an
            -- external system can POST to; token_hash is the SHA-256 of a
            -- per-hook bearer secret (NOT the JWT — a leaked hook token fires
            -- only its one hook), prompt_template is rendered with the request
            -- body and run through the heartbeat-style contained mini loop.
            CREATE TABLE IF NOT EXISTS webhooks (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                name            TEXT NOT NULL UNIQUE,
                token_hash      TEXT NOT NULL,
                prompt_template TEXT NOT NULL,
                enabled         BOOLEAN NOT NULL DEFAULT 1,
                created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            -- Milestone AN — durable in-flight run_task rows. A row exists only
            -- while an autonomous task is running (INSERT at launch, DELETE once
            -- its task_results row is written); any row surviving a restart is a
            -- task the process died mid-run, swept into an "interrupted"
            -- task_result at startup.
            CREATE TABLE IF NOT EXISTS running_tasks (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                goal        TEXT NOT NULL,
                origin      TEXT NOT NULL DEFAULT 'chat',   -- chat | schedule
                started_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            -- Milestone AB — semantic memory: one float32-BLOB embedding per
            -- note/fact/document, keyed by (kind, ref) so re-indexing upserts.
            CREATE TABLE IF NOT EXISTS semantic_memory (
                kind        TEXT NOT NULL,                  -- note | fact | document
                ref         TEXT NOT NULL,                  -- title | key | path
                text        TEXT NOT NULL,
                vector      BLOB NOT NULL,
                updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (kind, ref)
            );
            -- Milestone BA — session metadata for the sidebar Recent list.
            -- Rows materialize on first message (save_message upserts), so an
            -- abandoned "New chat" never leaves an empty entry.
            CREATE TABLE IF NOT EXISTS sessions (
                id             TEXT PRIMARY KEY,
                title          TEXT NOT NULL DEFAULT '',
                active_leaf_id INTEGER,   -- Milestone BG — tip of the active branch
                created_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            -- Custom zero-LLM voice/chat phrases (quick_commands.py): a
            -- user-defined trigger ("daddy's home") mapped to a light/switch
            -- action, matched exactly (normalized) with no model round-trip —
            -- Settings-managed since a phrase is personal and shouldn't need a
            -- code change. phrase is UNIQUE on its normalized form.
            CREATE TABLE IF NOT EXISTS custom_phrases (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                phrase        TEXT NOT NULL UNIQUE,
                action        TEXT NOT NULL,            -- on | off | toggle | none
                device_filter TEXT NOT NULL DEFAULT '', -- substring match; '' = all lights/switches
                spotify_query TEXT NOT NULL DEFAULT '', -- optional query to start playing
                brightness_pct INTEGER,                 -- optional 1-100 scene brightness
                rgb_color TEXT NOT NULL DEFAULT '',     -- optional "r,g,b" scene color
                created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            -- Structured multi-action room scenes. Kept separate from legacy
            -- phrases so existing zero-LLM shortcuts stay fully compatible.
            CREATE TABLE IF NOT EXISTS room_scenes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                trigger TEXT NOT NULL UNIQUE,
                actions_json TEXT NOT NULL DEFAULT '[]',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS routines (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                scene_trigger TEXT NOT NULL DEFAULT '',
                schedule TEXT NOT NULL DEFAULT '',
                condition TEXT NOT NULL DEFAULT '',
                enabled BOOLEAN NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        # Phase 35 migration — reminders tables created before the condition
        # column existed need it added (CREATE TABLE IF NOT EXISTS won't).
        async with db.execute("PRAGMA table_info(reminders)") as cursor:
            columns = [row[1] for row in await cursor.fetchall()]
        if "condition" not in columns:
            await db.execute("ALTER TABLE reminders ADD COLUMN condition TEXT NOT NULL DEFAULT ''")
        async with db.execute("PRAGMA table_info(facts)") as cursor:
            columns = [row[1] for row in await cursor.fetchall()]
        if "pinned" not in columns:
            await db.execute("ALTER TABLE facts ADD COLUMN pinned BOOLEAN NOT NULL DEFAULT 0")
        async with db.execute("PRAGMA table_info(task_results)") as cursor:
            columns = [row[1] for row in await cursor.fetchall()]
        if "status" not in columns:
            await db.execute(
                "ALTER TABLE task_results ADD COLUMN status TEXT NOT NULL DEFAULT 'success'"
            )
        # Milestone BG migration — pre-BG history is linear, so each message's
        # parent is simply the previous row in its session; every existing
        # transcript becomes a single chain and behavior is unchanged until a
        # retry/edit actually forks it.
        async with db.execute("PRAGMA table_info(conversations)") as cursor:
            columns = [row[1] for row in await cursor.fetchall()]
        if "parent_id" not in columns:
            await db.execute("ALTER TABLE conversations ADD COLUMN parent_id INTEGER")
            await db.execute(
                "UPDATE conversations SET parent_id = ("
                "    SELECT MAX(c2.id) FROM conversations c2"
                "    WHERE c2.session_id = conversations.session_id AND c2.id < conversations.id"
                ")"
            )
        async with db.execute("PRAGMA table_info(custom_phrases)") as cursor:
            columns = [row[1] for row in await cursor.fetchall()]
        if "spotify_query" not in columns:
            await db.execute(
                "ALTER TABLE custom_phrases ADD COLUMN spotify_query TEXT NOT NULL DEFAULT ''"
            )
        if "brightness_pct" not in columns:
            await db.execute("ALTER TABLE custom_phrases ADD COLUMN brightness_pct INTEGER")
        if "rgb_color" not in columns:
            await db.execute("ALTER TABLE custom_phrases ADD COLUMN rgb_color TEXT NOT NULL DEFAULT ''")
        # After the column exists either way — an old DB's executescript above
        # couldn't have created this index (no such column yet).
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_conversations_parent ON conversations(parent_id)"
        )
        # Tool-call visibility — pre-existing rows get NULL (no badge shown);
        # new assistant replies that used tools store their names as a JSON list.
        async with db.execute("PRAGMA table_info(conversations)") as cursor:
            columns = [row[1] for row in await cursor.fetchall()]
        if "tools_used" not in columns:
            await db.execute("ALTER TABLE conversations ADD COLUMN tools_used TEXT")
        # Editable, disabled-by-default dorm routine starters. A scene is only
        # run after the owner links/creates its matching trigger.
        await db.executemany(
            "INSERT OR IGNORE INTO routines (name, scene_trigger, schedule, condition) VALUES (?, ?, ?, ?)",
            [("Good morning", "good morning", "07:30 weekdays", "when occupancy is detected"), ("Leaving", "leaving", "", "after 15 minutes without motion"), ("Movie night", "movie night", "20:00 weekends", ""), ("Focus mode", "focus mode", "09:00 weekdays", ""), ("Bedtime", "bedtime", "23:30 daily", "")],
        )
        await db.commit()
        async with db.execute("PRAGMA table_info(sessions)") as cursor:
            columns = [row[1] for row in await cursor.fetchall()]
        if "active_leaf_id" not in columns:
            await db.execute("ALTER TABLE sessions ADD COLUMN active_leaf_id INTEGER")
            await db.execute(
                "UPDATE sessions SET active_leaf_id = ("
                "    SELECT MAX(id) FROM conversations WHERE session_id = sessions.id"
                ")"
            )
        # Milestone BA migration — all pre-BA history lives on in exactly one
        # listed conversation: "main" (the permanent home for web-default, voice,
        # Telegram, and device traffic), seeded as General. Other pre-BA session
        # ids (debug leftovers) deliberately get no row — they'd clutter the
        # Recent list; save_message materializes one if they're ever written to.
        await db.execute("INSERT OR IGNORE INTO sessions (id, title) VALUES ('main', 'General')")
        await db.commit()


# Milestone BG — history is the ACTIVE PATH: the parent chain from the
# session's active leaf back to the root, ordered by id ascending (a parent is
# always older than its children, so id order along the path is turn order).
# Messages on abandoned branches stay in the table but leave the transcript.

async def _active_leaf(db, session_id: str) -> int | None:
    """The session's branch tip. Falls back to the newest message for sessions
    that predate the sessions table (pre-BA debug ids have no row)."""
    async with db.execute(
        "SELECT COALESCE((SELECT active_leaf_id FROM sessions WHERE id = ?),"
        " (SELECT MAX(id) FROM conversations WHERE session_id = ?))",
        (session_id, session_id),
    ) as cursor:
        row = await cursor.fetchone()
    return row[0]


async def _get_path(db, leaf_id: int, limit: int) -> list:
    """Last `limit` messages of the parent chain ending at leaf_id, oldest first."""
    async with db.execute(
        """
        WITH RECURSIVE path(id, parent_id, role, content, created_at, tools_used) AS (
            SELECT id, parent_id, role, content, created_at, tools_used
            FROM conversations WHERE id = ?
            UNION ALL
            SELECT c.id, c.parent_id, c.role, c.content, c.created_at, c.tools_used
            FROM conversations c JOIN path p ON c.id = p.parent_id
        )
        SELECT id, parent_id, role, content, created_at, tools_used FROM (
            SELECT * FROM path ORDER BY id DESC LIMIT ?
        ) ORDER BY id ASC
        """,
        (leaf_id, limit),
    ) as cursor:
        return await cursor.fetchall()


async def get_history(session_id: str, limit: int = 20) -> list[dict]:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        leaf = await _active_leaf(db, session_id)
        if leaf is None:
            return []
        rows = await _get_path(db, leaf, limit)
    return [{"role": r["role"], "content": r["content"]} for r in rows]


async def get_history_with_times(session_id: str, limit: int = 50) -> list[dict]:
    """Like get_history but with id/created_at/siblings — for the UI transcript,
    never the LLM (extra keys in an LLM messages list would break completions).
    `siblings` lists every message id sharing this message's parent (self
    included, id order) — >1 means the UI shows branch controls."""
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        leaf = await _active_leaf(db, session_id)
        if leaf is None:
            return []
        rows = await _get_path(db, leaf, limit)
        siblings: dict[int | None, list[int]] = {}
        parents = {r["parent_id"] for r in rows}
        non_null = sorted(p for p in parents if p is not None)
        if non_null:
            placeholders = ",".join("?" * len(non_null))
            async with db.execute(
                f"SELECT id, parent_id FROM conversations WHERE parent_id IN ({placeholders}) ORDER BY id",
                non_null,
            ) as cursor:
                for sib in await cursor.fetchall():
                    siblings.setdefault(sib["parent_id"], []).append(sib["id"])
        if None in parents:
            async with db.execute(
                "SELECT id FROM conversations WHERE parent_id IS NULL AND session_id = ? ORDER BY id",
                (session_id,),
            ) as cursor:
                siblings[None] = [sib["id"] for sib in await cursor.fetchall()]
    return [
        {
            "id": r["id"], "role": r["role"], "content": r["content"],
            "created_at": r["created_at"], "siblings": siblings.get(r["parent_id"], [r["id"]]),
            "tools_used": json.loads(r["tools_used"]) if r["tools_used"] else [],
        }
        for r in rows
    ]


async def get_history_path(anchor_id: int, limit: int = 20) -> list[dict]:
    """LLM-shaped history for the path ENDING at anchor_id (inclusive) — the
    context a retry/edit turn regenerates from, regardless of the active leaf."""
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        rows = await _get_path(db, anchor_id, limit)
    return [{"role": r["role"], "content": r["content"]} for r in rows]


async def get_message(message_id: int) -> dict | None:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, session_id, role, content, parent_id FROM conversations WHERE id = ?",
            (message_id,),
        ) as cursor:
            row = await cursor.fetchone()
    if row is None:
        return None
    return {
        "id": row["id"], "session_id": row["session_id"], "role": row["role"],
        "content": row["content"], "parent_id": row["parent_id"],
    }


async def set_active_leaf(session_id: str, message_id: int | None) -> None:
    """Point the session at another branch tip (retry anchoring, branch switch).
    Upserts so pre-BA sessions without a row still get anchored; deliberately
    does not touch updated_at — navigation isn't new activity."""
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute(
            "INSERT INTO sessions (id, active_leaf_id) VALUES (?, ?) "
            "ON CONFLICT(id) DO UPDATE SET active_leaf_id = excluded.active_leaf_id",
            (session_id, message_id),
        )
        await db.commit()


async def resolve_branch_leaf(message_id: int) -> int:
    """The tip reached by descending from message_id, taking the newest child at
    each step — where a branch switch lands the transcript."""
    async with aiosqlite.connect(_db_path()) as db:
        current = message_id
        while True:
            async with db.execute(
                "SELECT MAX(id) FROM conversations WHERE parent_id = ?", (current,)
            ) as cursor:
                row = await cursor.fetchone()
            if row[0] is None:
                return current
            current = row[0]


async def get_messages_since(session_id: str, after_id: int) -> list[dict]:
    """Raw table order, branches included — deliberately NOT path-aware. Its two
    consumers (the rolling summarizer, sleep-memory extraction) are cursor-based
    lossy digests; folding abandoned-branch content in is harmless, while a
    path-aware cursor would skip or double-count messages on branch switches."""
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, role, content FROM conversations WHERE session_id = ? AND id > ? ORDER BY id ASC",
            (session_id, after_id),
        ) as cursor:
            rows = await cursor.fetchall()
    return [{"id": r["id"], "role": r["role"], "content": r["content"]} for r in rows]


_UNSET = object()  # sentinel: save_message's parent_id default (None means root)


async def save_message(
    session_id: str, role: str, content: str, parent_id: int | None = _UNSET,
    tools_used: list[str] | None = None,
) -> int:
    """Append a message and return its id. By default it chains onto the active
    leaf (linear conversation); an explicit parent_id attaches it elsewhere
    (Milestone BG retry/edit fork points; None starts a new root). Either way
    the new message becomes the active leaf — writing IS switching to that branch.
    tools_used records which tools produced this reply, for the chat UI's
    tool-call dropdown to survive a page reload."""
    async with aiosqlite.connect(_db_path()) as db:
        if parent_id is _UNSET:
            parent_id = await _active_leaf(db, session_id)
        cursor = await db.execute(
            "INSERT INTO conversations (session_id, role, content, parent_id, tools_used) VALUES (?, ?, ?, ?, ?)",
            (session_id, role, content, parent_id, json.dumps(tools_used) if tools_used else None),
        )
        message_id = cursor.lastrowid
        # Milestone BA — every write path (chat, voice, Telegram, interrupted
        # streams) keeps the session row current for the Recent list.
        await db.execute(
            "INSERT INTO sessions (id, active_leaf_id) VALUES (?, ?) "
            "ON CONFLICT(id) DO UPDATE SET "
            "updated_at = CURRENT_TIMESTAMP, active_leaf_id = excluded.active_leaf_id",
            (session_id, message_id),
        )
        await db.commit()
        return message_id


async def list_sessions(limit: int = 20) -> list[dict]:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, title, updated_at FROM sessions ORDER BY updated_at DESC, id LIMIT ?",
            (limit,),
        ) as cursor:
            rows = await cursor.fetchall()
    return [{"id": r["id"], "title": r["title"], "updated_at": r["updated_at"]} for r in rows]


async def get_session_title(session_id: str) -> str | None:
    """Title of a session — '' if untitled, None if the row doesn't exist yet."""
    async with aiosqlite.connect(_db_path()) as db:
        async with db.execute("SELECT title FROM sessions WHERE id = ?", (session_id,)) as cursor:
            row = await cursor.fetchone()
    return row[0] if row else None


async def set_session_title(session_id: str, title: str) -> None:
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute("UPDATE sessions SET title = ? WHERE id = ?", (title, session_id))
        await db.commit()


async def delete_session(session_id: str) -> bool:
    """Milestone BE — remove a session and everything it owns (messages +
    rolling summary) in one transaction. Returns False if no such session."""
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        if cursor.rowcount == 0:
            return False
        await db.execute("DELETE FROM conversations WHERE session_id = ?", (session_id,))
        await db.execute("DELETE FROM summary WHERE session_id = ?", (session_id,))
        await db.commit()
    return True


async def search_sessions(query: str, limit: int = 50) -> list[dict]:
    """Milestone BE — sidebar search: case-insensitive substring match over
    session titles and message content, across all sessions (the Recent list
    only shows the latest 20)."""
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = f"%{escaped}%"
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """
            SELECT id, title, updated_at FROM sessions s
            WHERE title LIKE ? ESCAPE '\\'
               OR EXISTS (
                    SELECT 1 FROM conversations c
                    WHERE c.session_id = s.id AND c.content LIKE ? ESCAPE '\\'
               )
            ORDER BY updated_at DESC, id LIMIT ?
            """,
            (pattern, pattern, limit),
        ) as cursor:
            rows = await cursor.fetchall()
    return [{"id": r["id"], "title": r["title"], "updated_at": r["updated_at"]} for r in rows]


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
    await _semantic_index("fact", key, f"{key}: {value}")


async def forget_fact(key: str) -> None:
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute("DELETE FROM facts WHERE key = ?", (key,))
        await db.commit()
    await _semantic_drop("fact", key)


async def get_facts() -> dict[str, str]:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT key, value FROM facts ORDER BY key") as cursor:
            rows = await cursor.fetchall()
    return {r["key"]: r["value"] for r in rows}


def _query_terms(text: str) -> set[str]:
    return {word for word in re.findall(r"[a-z0-9']+", text.lower()) if len(word) > 2}


async def context_for_turn(query: str, session_id: str) -> dict[str, list[str] | str]:
    """Tiered, bounded memory context for one turn.

    Core memory is the user-controlled pinned facts; stable facts and episodic
    assistant observations are scored by query overlap plus recency. Optional
    semantic hits complement this lexical path when the local embedding model is
    enabled. This avoids stuffing every saved fact into every prompt.
    """
    terms = _query_terms(query)
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT key, value, pinned, updated_at FROM facts ORDER BY updated_at DESC") as cursor:
            facts = [dict(row) for row in await cursor.fetchall()]
        # Episodic memory must follow the active conversation path. Fetching
        # every assistant row leaks replies from abandoned edit/retry branches
        # back into the model's system prompt.
        leaf = await _active_leaf(db, session_id)
        path = await _get_path(db, leaf, 40) if leaf is not None else []
        episodes = [dict(row) for row in reversed(path) if row["role"] == "assistant"]
    pinned = [f"{row['key']}: {row['value']}" for row in facts if row["pinned"]]
    scored = []
    for index, row in enumerate(facts):
        overlap = len(terms & _query_terms(f"{row['key']} {row['value']}"))
        if overlap or row["pinned"]:
            scored.append((overlap * 10 + (5 if row["pinned"] else 0) - index * .05, f"{row['key']}: {row['value']}"))
    relevant_facts = [value for _, value in sorted(scored, reverse=True) if value not in pinned][:6]
    ranked_episodes = []
    for index, row in enumerate(episodes):
        overlap = len(terms & _query_terms(row["content"]))
        if overlap:
            ranked_episodes.append((overlap * 10 - index * .1, " ".join(row["content"].split())[:360]))
    episodic = [value for _, value in sorted(ranked_episodes, reverse=True)[:3]]
    if get_settings().semantic_memory_enabled and terms:
        import semantic
        for hit in await semantic.search(query, kinds=["fact", "note"], k=3):
            line = f"Related {hit['kind']}: {hit['text'][:300]}"
            if line not in relevant_facts and line not in episodic:
                episodic.append(line)
    return {"pinned": pinned[:8], "facts": relevant_facts, "episodes": episodic, "summary": await get_summary(session_id)}


async def get_sleep_cursor(key: str) -> int:
    """Milestone AF — persistent cursor for the sleep-memory passes (like the
    summary table's last_summarized_id, but not tied to a summary row)."""
    async with aiosqlite.connect(_db_path()) as db:
        async with db.execute("SELECT value FROM sleep_state WHERE key = ?", (key,)) as cursor:
            row = await cursor.fetchone()
    return int(row[0]) if row else 0


async def save_sleep_cursor(key: str, value: int) -> None:
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute(
            """
            INSERT INTO sleep_state (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, str(value)),
        )
        await db.commit()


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


async def create_reminder(message: str, fire_at: str, condition: str = "") -> int:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute(
            "INSERT INTO reminders (message, fire_at, condition) VALUES (?, ?, ?)",
            (message, fire_at, condition),
        )
        await db.commit()
        return cursor.lastrowid


async def list_reminders() -> list[dict]:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, message, fire_at, condition FROM reminders WHERE delivered = 0 ORDER BY fire_at"
        ) as cursor:
            rows = await cursor.fetchall()
    return [
        {"id": r["id"], "message": r["message"], "fire_at": r["fire_at"], "condition": r["condition"]}
        for r in rows
    ]


async def cancel_reminder(reminder_id: int) -> bool:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))
        await db.commit()
        return cursor.rowcount > 0


async def create_task(title: str, description: str = "") -> int:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute(
            "INSERT INTO tasks (title, description) VALUES (?, ?)", (title, description)
        )
        await db.commit()
        return cursor.lastrowid


async def list_tasks(status: str = "pending") -> list[dict]:
    async with aiosqlite.connect(_db_path()) as db:
        if status == "all":
            cursor = await db.execute(
                "SELECT id, title, description, status FROM tasks ORDER BY created_at"
            )
        else:
            cursor = await db.execute(
                "SELECT id, title, description, status FROM tasks WHERE status = ? ORDER BY created_at",
                (status,),
            )
        rows = await cursor.fetchall()
    return [{"id": r[0], "title": r[1], "description": r[2], "status": r[3]} for r in rows]


async def complete_task(task_id: int) -> bool:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute(
            "UPDATE tasks SET status = 'done', completed_at = ? WHERE id = ? AND status = 'pending'",
            (datetime.now().isoformat(), task_id),
        )
        await db.commit()
        return cursor.rowcount > 0


async def delete_task(task_id: int) -> bool:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        await db.commit()
        return cursor.rowcount > 0


async def create_note(title: str, body: str = "") -> None:
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute(
            """
            INSERT INTO notes (title, body)
            VALUES (?, ?)
            ON CONFLICT(title) DO UPDATE SET body = excluded.body, updated_at = CURRENT_TIMESTAMP
            """,
            (title, body),
        )
        await db.commit()
    await _semantic_index("note", title, f"{title}\n{body}")


async def list_notes() -> list[dict]:
    async with aiosqlite.connect(_db_path()) as db:
        async with db.execute("SELECT id, title FROM notes ORDER BY updated_at DESC") as cursor:
            rows = await cursor.fetchall()
    return [{"id": r[0], "title": r[1]} for r in rows]


async def read_note(title: str) -> str | None:
    async with aiosqlite.connect(_db_path()) as db:
        async with db.execute("SELECT body FROM notes WHERE title = ?", (title,)) as cursor:
            row = await cursor.fetchone()
    return row[0] if row else None


async def delete_note(title: str) -> bool:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute("DELETE FROM notes WHERE title = ?", (title,))
        await db.commit()
        deleted = cursor.rowcount > 0
    await _semantic_drop("note", title)
    return deleted


async def create_contact(
    name: str, email: str = "", phone: str = "", relationship: str = "", notes: str = ""
) -> bool:
    try:
        async with aiosqlite.connect(_db_path()) as db:
            await db.execute(
                "INSERT INTO contacts (name, email, phone, relationship, notes) VALUES (?, ?, ?, ?, ?)",
                (name, email, phone, relationship, notes),
            )
            await db.commit()
        return True
    except Exception:
        return False


async def list_contacts() -> list[dict]:
    async with aiosqlite.connect(_db_path()) as db:
        async with db.execute(
            "SELECT id, name, relationship FROM contacts ORDER BY name"
        ) as cursor:
            rows = await cursor.fetchall()
    return [{"id": r[0], "name": r[1], "relationship": r[2]} for r in rows]


async def get_contact(name: str) -> dict | None:
    async with aiosqlite.connect(_db_path()) as db:
        async with db.execute(
            "SELECT name, email, phone, relationship, notes FROM contacts WHERE name = ?", (name,)
        ) as cursor:
            row = await cursor.fetchone()
    if not row:
        return None
    return {"name": row[0], "email": row[1], "phone": row[2], "relationship": row[3], "notes": row[4]}


async def update_contact(
    name: str,
    email: str | None = None,
    phone: str | None = None,
    relationship: str | None = None,
    notes: str | None = None,
) -> bool:
    sets, params = [], []
    for field, val in [("email", email), ("phone", phone), ("relationship", relationship), ("notes", notes)]:
        if val is not None:
            sets.append(f"{field} = ?")
            params.append(val)
    if not sets:
        return False
    sets.append("updated_at = ?")
    params.append(datetime.now().isoformat())
    params.append(name)
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute(
            f"UPDATE contacts SET {', '.join(sets)} WHERE name = ?", params
        )
        await db.commit()
        return cursor.rowcount > 0


async def delete_contact(name: str) -> bool:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute("DELETE FROM contacts WHERE name = ?", (name,))
        await db.commit()
        return cursor.rowcount > 0


async def get_due_reminders() -> list[dict]:
    # Compare against a Python-computed timestamp in the same local, ISO format
    # the model is told to produce (agent.py's system prompt) — SQLite's
    # CURRENT_TIMESTAMP is UTC and space-separated, not lexicographically
    # comparable to that format.
    # Only unconditional reminders — conditional ones go through
    # get_due_conditional_reminders so the caller can evaluate the condition
    # before deciding to deliver or requeue.
    now = datetime.now().isoformat()
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, message, fire_at FROM reminders WHERE delivered = 0 AND condition = '' AND fire_at <= ?",
            (now,),
        ) as cursor:
            rows = await cursor.fetchall()
        due = [{"id": r["id"], "message": r["message"], "fire_at": r["fire_at"]} for r in rows]
        if due:
            ids = [r["id"] for r in due]
            placeholders = ",".join("?" * len(ids))
            await db.execute(f"UPDATE reminders SET delivered = 1 WHERE id IN ({placeholders})", ids)
            await db.commit()
    return due


async def get_due_conditional_reminders() -> list[dict]:
    # Does NOT mark delivered — the caller evaluates the condition and then
    # either mark_reminder_delivered()s or requeue_reminder()s each one.
    now = datetime.now().isoformat()
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, message, fire_at, condition FROM reminders "
            "WHERE delivered = 0 AND condition != '' AND fire_at <= ?",
            (now,),
        ) as cursor:
            rows = await cursor.fetchall()
    return [
        {"id": r["id"], "message": r["message"], "fire_at": r["fire_at"], "condition": r["condition"]}
        for r in rows
    ]


async def mark_reminder_delivered(reminder_id: int) -> None:
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute("UPDATE reminders SET delivered = 1 WHERE id = ?", (reminder_id,))
        await db.commit()


async def requeue_reminder(reminder_id: int, next_check_at: str) -> None:
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute("UPDATE reminders SET fire_at = ? WHERE id = ?", (next_check_at, reminder_id))
        await db.commit()


async def create_briefing(content: str) -> int:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute("INSERT INTO briefings (content) VALUES (?)", (content,))
        await db.commit()
        return cursor.lastrowid


async def get_due_briefings() -> list[dict]:
    # Marks delivered in the same call that returns them — same pattern as
    # get_due_reminders.
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, content, created_at FROM briefings WHERE delivered = 0"
        ) as cursor:
            rows = await cursor.fetchall()
        due = [{"id": r["id"], "content": r["content"], "created_at": r["created_at"]} for r in rows]
        if due:
            ids = [r["id"] for r in due]
            placeholders = ",".join("?" * len(ids))
            await db.execute(f"UPDATE briefings SET delivered = 1 WHERE id IN ({placeholders})", ids)
            await db.commit()
    return due


async def create_task_result(goal: str, content: str, status: str = "success") -> int:
    if status not in {"success", "warning", "error"}:
        raise ValueError("task result status must be success, warning, or error")
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute(
            "INSERT INTO task_results (goal, content, status) VALUES (?, ?, ?)",
            (goal, content, status),
        )
        await db.commit()
        return cursor.lastrowid


async def get_due_task_results() -> list[dict]:
    # Marks delivered in the same call that returns them — same pattern as
    # get_due_briefings.
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, goal, content, status, created_at FROM task_results WHERE delivered = 0"
        ) as cursor:
            rows = await cursor.fetchall()
        due = [
            {"id": r["id"], "goal": r["goal"], "content": r["content"],
             "status": r["status"], "created_at": r["created_at"]}
            for r in rows
        ]
        if due:
            ids = [r["id"] for r in due]
            placeholders = ",".join("?" * len(ids))
            await db.execute(f"UPDATE task_results SET delivered = 1 WHERE id IN ({placeholders})", ids)
            await db.commit()
    return due


def _activity_dict(row) -> dict:
    return {
        "id": row["id"], "kind": row["kind"], "title": row["title"],
        "body": row["body"], "severity": row["severity"],
        "source_key": row["source_key"], "read_at": row["read_at"],
        "created_at": row["created_at"],
    }


async def create_activity_item(
    kind: str, title: str, body: str, severity: str, source_key: str
) -> tuple[dict, bool]:
    """Insert once, returning (item, created), and retain the newest 200."""
    if severity not in {"info", "success", "warning", "error"}:
        raise ValueError("invalid activity severity")
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "INSERT OR IGNORE INTO activity_items "
            "(kind, title, body, severity, source_key) VALUES (?, ?, ?, ?, ?)",
            (kind, title, body, severity, source_key),
        )
        created = cursor.rowcount > 0
        await db.execute(
            "DELETE FROM activity_items WHERE id NOT IN "
            "(SELECT id FROM activity_items ORDER BY created_at DESC, id DESC LIMIT 200)"
        )
        async with db.execute(
            "SELECT id, kind, title, body, severity, source_key, read_at, created_at "
            "FROM activity_items WHERE source_key = ?", (source_key,),
        ) as rows:
            row = await rows.fetchone()
        await db.commit()
    if row is None:
        raise RuntimeError("activity item fell outside retention")
    return _activity_dict(row), created


async def list_activity_items(limit: int = 200) -> list[dict]:
    limit = max(1, min(int(limit), 200))
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, kind, title, body, severity, source_key, read_at, created_at "
            "FROM activity_items ORDER BY created_at DESC, id DESC LIMIT ?", (limit,),
        ) as cursor:
            rows = await cursor.fetchall()
    return [_activity_dict(row) for row in rows]


async def unread_activity_count() -> int:
    async with aiosqlite.connect(_db_path()) as db:
        async with db.execute(
            "SELECT COUNT(*) FROM activity_items WHERE read_at IS NULL"
        ) as cursor:
            row = await cursor.fetchone()
    return int(row[0])


async def read_all_activity() -> int:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute(
            "UPDATE activity_items SET read_at = CURRENT_TIMESTAMP WHERE read_at IS NULL"
        )
        await db.commit()
        return cursor.rowcount


async def delete_activity_item(item_id: int) -> bool:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute("DELETE FROM activity_items WHERE id = ?", (item_id,))
        await db.commit()
        return cursor.rowcount > 0


async def create_webhook(name: str, token_hash: str, prompt_template: str) -> int:
    """Milestone AL — persist a webhook. Raises aiosqlite.IntegrityError if the
    name is already taken (UNIQUE); the API turns that into a 409."""
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute(
            "INSERT INTO webhooks (name, token_hash, prompt_template) VALUES (?, ?, ?)",
            (name, token_hash, prompt_template),
        )
        await db.commit()
        return cursor.lastrowid


async def list_webhooks() -> list[dict]:
    """Metadata only — token_hash is never returned (the secret is shown once at
    creation and unrecoverable after)."""
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, name, prompt_template, enabled, created_at FROM webhooks ORDER BY id"
        ) as cursor:
            rows = await cursor.fetchall()
    return [
        {
            "id": r["id"], "name": r["name"], "prompt_template": r["prompt_template"],
            "enabled": bool(r["enabled"]), "created_at": r["created_at"],
        }
        for r in rows
    ]


async def get_webhook_by_name(name: str) -> dict | None:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, name, token_hash, prompt_template, enabled FROM webhooks WHERE name = ?",
            (name,),
        ) as cursor:
            row = await cursor.fetchone()
    if row is None:
        return None
    return {
        "id": row["id"], "name": row["name"], "token_hash": row["token_hash"],
        "prompt_template": row["prompt_template"], "enabled": bool(row["enabled"]),
    }


async def set_webhook_enabled(webhook_id: int, enabled: bool) -> bool:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute(
            "UPDATE webhooks SET enabled = ? WHERE id = ?", (1 if enabled else 0, webhook_id)
        )
        await db.commit()
        return cursor.rowcount > 0


async def delete_webhook(webhook_id: int) -> bool:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute("DELETE FROM webhooks WHERE id = ?", (webhook_id,))
        await db.commit()
        return cursor.rowcount > 0


def _normalize_phrase(phrase: str) -> str:
    """Lowercased, whitespace-collapsed, trailing punctuation stripped — so
    "Daddy's home!" (typed) and "daddy's home" (STT) match the same row."""
    normalized = " ".join(phrase.strip().lower().split()).rstrip(".!?")
    return re.sub(r"\s+(?:please|pls)$", "", normalized)


async def create_custom_phrase(
    phrase: str, action: str, device_filter: str = "", spotify_query: str = "",
    brightness_pct: int | None = None, rgb_color: str = "",
) -> int:
    """quick_commands.py trigger phrase → light/switch action. Raises
    aiosqlite.IntegrityError if the normalized phrase is already registered;
    the API turns that into a 409."""
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute(
            "INSERT INTO custom_phrases (phrase, action, device_filter, spotify_query, brightness_pct, rgb_color) VALUES (?, ?, ?, ?, ?, ?)",
            (_normalize_phrase(phrase), action, device_filter, spotify_query, brightness_pct, rgb_color),
        )
        await db.commit()
        return cursor.lastrowid


async def list_custom_phrases() -> list[dict]:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, phrase, action, device_filter, spotify_query, brightness_pct, rgb_color, created_at "
            "FROM custom_phrases ORDER BY id"
        ) as cursor:
            rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def find_custom_phrase(text: str) -> dict | None:
    """Exact match on the normalized form — quick_commands.py's matcher."""
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, phrase, action, device_filter, spotify_query, brightness_pct, rgb_color FROM custom_phrases WHERE phrase = ?",
            (_normalize_phrase(text),),
        ) as cursor:
            row = await cursor.fetchone()
    return dict(row) if row else None


async def delete_custom_phrase(phrase_id: int) -> bool:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute("DELETE FROM custom_phrases WHERE id = ?", (phrase_id,))
        await db.commit()
        return cursor.rowcount > 0


async def create_room_scene(name: str, trigger: str, actions: list[dict]) -> int:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute(
            "INSERT INTO room_scenes (name, trigger, actions_json) VALUES (?, ?, ?)",
            (name.strip(), _normalize_phrase(trigger), json.dumps(actions)),
        )
        await db.commit()
        return cursor.lastrowid


async def list_room_scenes() -> list[dict]:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM room_scenes ORDER BY name COLLATE NOCASE") as cursor:
            rows = await cursor.fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["actions"] = json.loads(item.pop("actions_json"))
        result.append(item)
    return result


async def get_room_scene(scene_id: int) -> dict | None:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM room_scenes WHERE id = ?", (scene_id,)) as cursor:
            row = await cursor.fetchone()
    if row is None:
        return None
    item = dict(row)
    item["actions"] = json.loads(item.pop("actions_json"))
    return item


async def find_room_scene_trigger(text: str) -> dict | None:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM room_scenes WHERE trigger = ?", (_normalize_phrase(text),)) as cursor:
            row = await cursor.fetchone()
    if row is None:
        return None
    item = dict(row)
    item["actions"] = json.loads(item.pop("actions_json"))
    return item


async def delete_room_scene(scene_id: int) -> bool:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute("DELETE FROM room_scenes WHERE id = ?", (scene_id,))
        await db.commit()
        return cursor.rowcount > 0


async def list_routines() -> list[dict]:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM routines ORDER BY id") as cursor:
            return [dict(row) for row in await cursor.fetchall()]


async def update_routine(routine_id: int, enabled: bool, scene_trigger: str, schedule: str, condition: str) -> bool:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute("UPDATE routines SET enabled=?, scene_trigger=?, schedule=?, condition=? WHERE id=?", (enabled, _normalize_phrase(scene_trigger), schedule.strip(), condition.strip(), routine_id))
        await db.commit()
        return cursor.rowcount > 0


async def memory_dashboard() -> dict:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT key, value, pinned, updated_at FROM facts ORDER BY pinned DESC, updated_at DESC") as cursor:
            facts = [dict(row) for row in await cursor.fetchall()]
        async with db.execute("SELECT content, created_at FROM conversations WHERE role='assistant' ORDER BY id DESC LIMIT 12") as cursor:
            decisions = [dict(row) for row in await cursor.fetchall()]
    preferences = [fact for fact in facts if any(word in fact["key"].lower() for word in ("prefer", "favorite", "default", "usually", "like"))]
    return {"facts": facts, "preferences": preferences, "recent_decisions": decisions}


async def set_fact_pinned(key: str, pinned: bool) -> bool:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute("UPDATE facts SET pinned=? WHERE key=?", (pinned, key))
        await db.commit()
        return cursor.rowcount > 0


async def record_llm_metric(
    context: str,
    model: str,
    latency_ms: int,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    retried: int = 0,
) -> None:
    """Milestone AO — one row per completion call (see llm.py)."""
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute(
            "INSERT INTO llm_metrics "
            "(context, model, latency_ms, prompt_tokens, completion_tokens, retried) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (context, model, latency_ms, prompt_tokens, completion_tokens, retried),
        )
        await db.commit()


async def get_recent_llm_metrics(limit: int = 50) -> list[dict]:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, created_at, context, model, latency_ms, prompt_tokens, "
            "completion_tokens, retried FROM llm_metrics ORDER BY id DESC LIMIT ?",
            (limit,),
        ) as cursor:
            rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def get_llm_metrics_since(cutoff_iso: str) -> list[dict]:
    """Raw rows created at/after `cutoff_iso` — the caller computes aggregates
    (avg/p95 latency per context, tokens/day) so the SQL stays portable."""
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT context, model, latency_ms, prompt_tokens, completion_tokens, retried "
            "FROM llm_metrics WHERE created_at >= ? ORDER BY id",
            (cutoff_iso,),
        ) as cursor:
            rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def create_running_task(goal: str, origin: str) -> int:
    """Milestone AN — record an autonomous task as in-flight. INSERTed in
    launch_task before the asyncio task is created, DELETEd once its result row
    lands, so a leftover row means the process died mid-run."""
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute(
            "INSERT INTO running_tasks (goal, origin) VALUES (?, ?)", (goal, origin)
        )
        await db.commit()
        return cursor.lastrowid


async def delete_running_task(task_id: int) -> None:
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute("DELETE FROM running_tasks WHERE id = ?", (task_id,))
        await db.commit()


async def get_running_tasks() -> list[dict]:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, goal, origin, started_at FROM running_tasks ORDER BY id"
        ) as cursor:
            rows = await cursor.fetchall()
    return [
        {"id": r["id"], "goal": r["goal"], "origin": r["origin"], "started_at": r["started_at"]}
        for r in rows
    ]


async def create_schedule(prompt: str, schedule: str, next_run_at: str) -> int:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute(
            "INSERT INTO scheduled_tasks (prompt, schedule, next_run_at) VALUES (?, ?, ?)",
            (prompt, schedule, next_run_at),
        )
        await db.commit()
        return cursor.lastrowid


async def list_schedules() -> list[dict]:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, prompt, schedule, next_run_at, enabled, created_at "
            "FROM scheduled_tasks ORDER BY id"
        ) as cursor:
            rows = await cursor.fetchall()
    return [
        {
            "id": r["id"], "prompt": r["prompt"], "schedule": r["schedule"],
            "next_run_at": r["next_run_at"], "enabled": bool(r["enabled"]),
            "created_at": r["created_at"],
        }
        for r in rows
    ]


async def get_due_schedules() -> list[dict]:
    # Does NOT mark or advance anything — the caller (schedules.run_once)
    # advances next_run_at before launching, so a crash can't double-fire.
    now = datetime.now().isoformat()
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, prompt, schedule FROM scheduled_tasks "
            "WHERE enabled = 1 AND next_run_at <= ?",
            (now,),
        ) as cursor:
            rows = await cursor.fetchall()
    return [{"id": r["id"], "prompt": r["prompt"], "schedule": r["schedule"]} for r in rows]


async def advance_schedule(schedule_id: int, next_run_at: str) -> None:
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute(
            "UPDATE scheduled_tasks SET next_run_at = ? WHERE id = ?",
            (next_run_at, schedule_id),
        )
        await db.commit()


async def set_schedule_enabled(schedule_id: int, enabled: bool) -> bool:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute(
            "UPDATE scheduled_tasks SET enabled = ? WHERE id = ?",
            (1 if enabled else 0, schedule_id),
        )
        await db.commit()
        return cursor.rowcount > 0


async def delete_schedule(schedule_id: int) -> bool:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute("DELETE FROM scheduled_tasks WHERE id = ?", (schedule_id,))
        await db.commit()
        return cursor.rowcount > 0


async def add_transactions(rows: list[dict]) -> int:
    """Insert transactions, skipping exact (date, description, amount)
    duplicates — re-importing the same or an overlapping export is a no-op
    for rows already stored. Returns the number actually inserted."""
    added = 0
    async with aiosqlite.connect(_db_path()) as db:
        for row in rows:
            cursor = await db.execute(
                "SELECT 1 FROM transactions WHERE date = ? AND description = ? AND amount = ?",
                (row["date"], row["description"], row["amount"]),
            )
            if await cursor.fetchone():
                continue
            await db.execute(
                "INSERT INTO transactions (date, description, amount, category) VALUES (?, ?, ?, ?)",
                (row["date"], row["description"], row["amount"], row.get("category", "other")),
            )
            added += 1
        await db.commit()
    return added


async def list_transactions(period: str = "all", category: str = "", limit: int = 20) -> list[dict]:
    query = "SELECT id, date, description, amount, category FROM transactions"
    clauses: list[str] = []
    params: list = []
    if period != "all":
        clauses.append("date LIKE ?")
        params.append(period + "%")
    if category:
        clauses.append("category = ?")
        params.append(category)
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY date DESC LIMIT ?"
    params.append(limit)
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute(query, params)
        rows = await cursor.fetchall()
    return [
        {"id": r[0], "date": r[1], "description": r[2], "amount": r[3], "category": r[4]}
        for r in rows
    ]


async def get_spending_summary(period: str = "all") -> dict:
    """Per-category spending totals (as positive numbers) plus income and net
    for the period ('all', 'YYYY', or 'YYYY-MM')."""
    period_clause = "" if period == "all" else " AND date LIKE ?"
    params = [] if period == "all" else [period + "%"]
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute(
            f"SELECT category, SUM(amount) FROM transactions WHERE amount < 0{period_clause} "
            "GROUP BY category ORDER BY SUM(amount)",
            params,
        )
        spending = {r[0]: -r[1] for r in await cursor.fetchall()}
        cursor = await db.execute(
            f"SELECT COALESCE(SUM(amount), 0) FROM transactions WHERE amount > 0{period_clause}",
            params,
        )
        income = (await cursor.fetchone())[0]
    return {"spending": spending, "income": income, "net": income - sum(spending.values())}


# --- Device tokens (Milestone F) — revocable long-lived satellite credentials.
# The row's presence is the revocation control: delete = revoke.

async def create_device_token(id: str, name: str) -> None:
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute("INSERT INTO device_tokens (id, name) VALUES (?, ?)", (id, name))
        await db.commit()


async def list_device_tokens() -> list[dict]:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, name, created_at FROM device_tokens ORDER BY created_at DESC"
        ) as cursor:
            rows = await cursor.fetchall()
    return [{"id": r["id"], "name": r["name"], "created_at": r["created_at"]} for r in rows]


async def delete_device_token(id: str) -> bool:
    async with aiosqlite.connect(_db_path()) as db:
        cursor = await db.execute("DELETE FROM device_tokens WHERE id = ?", (id,))
        await db.commit()
        return cursor.rowcount > 0


async def device_token_exists(id: str) -> bool:
    async with aiosqlite.connect(_db_path()) as db:
        async with db.execute("SELECT 1 FROM device_tokens WHERE id = ?", (id,)) as cursor:
            return await cursor.fetchone() is not None


async def log_tool_call(
    tool: str, origin: str, detail: str, status: str = "ran", session_id: str = ""
) -> None:
    """Record one tool execution/refusal (Milestone J audit log). `detail` is a
    human summary (reuse agent._describe_action where defined) — NEVER raw args,
    to avoid persisting secret values."""
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute(
            "INSERT INTO audit_log (tool, origin, status, detail, session_id) VALUES (?, ?, ?, ?, ?)",
            (tool, origin, status, detail, session_id),
        )
        await db.commit()


async def get_audit_log(limit: int = 100) -> list[dict]:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, created_at, tool, origin, status, detail, session_id "
            "FROM audit_log ORDER BY id DESC LIMIT ?",
            (limit,),
        ) as cursor:
            rows = await cursor.fetchall()
    return [dict(r) for r in rows]
