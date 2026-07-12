"""Milestone AR — secrets at rest in the OS credential store (DPAPI via keyring).

`.env` holds every secret in plaintext. When `SECRETS_IN_KEYRING` is on, secret-
classed values move into the Windows Credential Manager (keyring) and `.env`
keeps only a `keyring:<ENV_KEY>` sentinel; the honest win is against *accidental*
exfiltration (folder syncs, backups of the install dir), since a local attacker
running as the user can read Credential Manager too.

Two seams:
- **write** — `envfile.write_env_values()` runs every write through
  `prepare_writes()`, which (flag on) stores each secret value in keyring and
  substitutes a sentinel. A keyring failure keeps the plaintext write — never a
  dangling sentinel that would lose the value.
- **read** — `config.Settings` resolves any sentinel field back through
  `resolve()` at load time, **unconditionally** (a sentinel must still resolve
  after the flag is turned off, until a plaintext write replaces it — the "never
  lock the user out" rule). Non-sentinel values are a cheap string check, so
  keyring is never imported on the common path.

Off by default (`SECRETS_IN_KEYRING=false`) = today's plaintext behavior exactly.
"""
import logging
import re

import config

logger = logging.getLogger(__name__)

SERVICE = "jarvis"
SENTINEL_PREFIX = "keyring:"

# The two most sensitive secrets live outside setup_api's _FIELDS (managed by
# /setup/secure and /setup/2fa), so seed them here; setup_api adds the rest of
# its secret-classed fields via register_secret_keys() at import.
SECRET_ENV_KEYS: set[str] = {"JARVIS_PASSWORD", "JWT_SECRET", "TOTP_SECRET"}


def register_secret_keys(keys) -> None:
    SECRET_ENV_KEYS.update(keys)


def _keyring():
    import keyring  # lazy — only imported once a sentinel or a keyring write appears

    return keyring


def is_sentinel(value) -> bool:
    return isinstance(value, str) and value.startswith(SENTINEL_PREFIX)


def _sentinel_for(env_key: str) -> str:
    return f"{SENTINEL_PREFIX}{env_key}"


def resolve(value: str) -> str:
    """A `keyring:<ENV_KEY>` sentinel → the real secret from the credential store;
    anything else is returned unchanged. A keyring failure resolves to "" (the
    field reads as unset) rather than crashing the app at startup."""
    if not is_sentinel(value):
        return value
    env_key = value[len(SENTINEL_PREFIX):]
    try:
        return _keyring().get_password(SERVICE, env_key) or ""
    except Exception:
        logger.warning("keyring read failed for %s; treating as unset", env_key)
        return ""


def prepare_writes(updates: dict[str, str]) -> dict[str, str]:
    """Substitute a keyring store + sentinel for each secret-classed value.
    Off (default), a non-secret key, an empty value, or an already-sentinel value
    pass through unchanged — so a planning-off run is byte-identical."""
    if not config.get_settings().secrets_in_keyring:
        return updates
    out = dict(updates)
    for key, value in updates.items():
        if key not in SECRET_ENV_KEYS or value == "" or is_sentinel(value):
            continue
        try:
            _keyring().set_password(SERVICE, key, value)
            out[key] = _sentinel_for(key)
        except Exception:
            logger.warning("keyring store failed for %s; keeping plaintext in .env", key)
    return out


def _raw_env(path) -> dict[str, str]:
    """Parse KEY=value from .env without pydantic — migrate needs the on-disk
    plaintext, not the already-resolved Settings value."""
    out: dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$", line)
            if m:
                out[m.group(1)] = m.group(2)
    return out


def migrate() -> list[str]:
    """Move any plaintext secret values still in .env into keyring, rewriting
    them as sentinels. Idempotent — already-sentinel values are skipped, so a
    second startup migrates nothing. Returns the keys migrated this run."""
    import envfile

    raw = _raw_env(envfile.ENV_PATH)
    updates: dict[str, str] = {}
    for key in SECRET_ENV_KEYS:
        value = raw.get(key, "")
        if not value or is_sentinel(value):
            continue
        try:
            _keyring().set_password(SERVICE, key, value)
            updates[key] = _sentinel_for(key)
        except Exception:
            logger.warning("keyring store failed for %s during migration; leaving plaintext", key)
    if updates:
        # values are already sentinels -> prepare_writes leaves them, no re-store
        envfile.write_env_values(updates)
    return sorted(updates)
