"""Line-surgery writer for the project-root .env file.

Replaces `KEY=...` lines in place (preserving comments, blank lines, and
ordering), appends keys that aren't present yet, and writes atomically via a
temp file + os.replace. Values are written raw — callers serialize (bools to
"true"/"false", lists to JSON) before calling.
"""

import os
import re

from config import _ENV_FILE

# Module-level so tests can monkeypatch a tmp path in one place.
ENV_PATH = _ENV_FILE


def write_env_values(updates: dict[str, str]) -> None:
    """Set each KEY=value in the .env file, creating it if missing."""
    # Milestone AR — when SECRETS_IN_KEYRING is on, secret-classed values are
    # stored in the OS credential store and only a sentinel is written here.
    import secrets_store

    updates = secrets_store.prepare_writes(updates)
    for key, value in updates.items():
        if "\n" in value or "\r" in value:
            raise ValueError(f"invalid newline in value for {key}")

    lines: list[str] = []
    if ENV_PATH.exists():
        lines = ENV_PATH.read_text(encoding="utf-8").splitlines()

    remaining = dict(updates)
    for i, line in enumerate(lines):
        match = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
        if not match:
            continue
        key = match.group(1)
        if key in remaining:
            lines[i] = f"{key}={remaining.pop(key)}"

    for key, value in remaining.items():
        lines.append(f"{key}={value}")

    tmp = ENV_PATH.with_name(".env.tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, ENV_PATH)

    # litellm's import calls load_dotenv(), copying the .env into os.environ,
    # and pydantic-settings gives real env vars precedence over the file — so
    # sync the process env too, or a fresh Settings() would keep seeing the
    # stale startup-time values until a restart.
    os.environ.update(updates)
