"""Milestone AR — secrets at rest (DPAPI via keyring).

Model-free and keyring-free: a dict-backed fake stands in for the OS credential
store (monkeypatched over secrets_store._keyring), so these run anywhere and
assert the plumbing — sentinel round-trip, plaintext fallback on keyring failure,
flag-off byte-identity, the Settings resolver, and migration idempotence.
"""
import os

import pytest

import config
import envfile
import secrets_store


class _FakeKeyring:
    def __init__(self):
        self.store: dict[tuple[str, str], str] = {}
        self.fail = False

    def set_password(self, service, key, value):
        if self.fail:
            raise RuntimeError("credential store unavailable")
        self.store[(service, key)] = value

    def get_password(self, service, key):
        if self.fail:
            raise RuntimeError("credential store unavailable")
        return self.store.get((service, key))


@pytest.fixture
def kr(monkeypatch):
    fake = _FakeKeyring()
    monkeypatch.setattr(secrets_store, "_keyring", lambda: fake)
    return fake


def _flag(monkeypatch, on: bool):
    s = config.Settings(secrets_in_keyring=on)
    monkeypatch.setattr(config, "get_settings", lambda: s)


@pytest.fixture
def clean_environ():
    before = dict(os.environ)
    yield
    for k in list(os.environ):
        if k not in before:
            del os.environ[k]
    os.environ.update(before)


# --- write path: secret -> keyring + sentinel; everything else untouched -----


def test_prepare_writes_stores_secret_and_leaves_sentinel(kr, monkeypatch):
    _flag(monkeypatch, True)
    out = secrets_store.prepare_writes({"JWT_SECRET": "topsecret", "OLLAMA_MODEL": "llama"})
    assert out["JWT_SECRET"] == "keyring:JWT_SECRET"  # sentinel in .env
    assert out["OLLAMA_MODEL"] == "llama"  # non-secret untouched
    assert kr.store[("jarvis", "JWT_SECRET")] == "topsecret"  # real value in keyring


def test_prepare_writes_off_is_plaintext(kr, monkeypatch):
    _flag(monkeypatch, False)
    out = secrets_store.prepare_writes({"JWT_SECRET": "topsecret"})
    assert out == {"JWT_SECRET": "topsecret"}  # byte-identical to today
    assert kr.store == {}  # keyring never touched


def test_prepare_writes_keeps_plaintext_on_keyring_failure(kr, monkeypatch):
    _flag(monkeypatch, True)
    kr.fail = True
    out = secrets_store.prepare_writes({"JWT_SECRET": "topsecret"})
    assert out == {"JWT_SECRET": "topsecret"}  # never a dangling sentinel


def test_prepare_writes_skips_empty_and_already_sentinel(kr, monkeypatch):
    _flag(monkeypatch, True)
    out = secrets_store.prepare_writes({"JWT_SECRET": "", "TOTP_SECRET": "keyring:TOTP_SECRET"})
    assert out == {"JWT_SECRET": "", "TOTP_SECRET": "keyring:TOTP_SECRET"}
    assert kr.store == {}


# --- read path ---------------------------------------------------------------


def test_resolve_roundtrip(kr):
    kr.store[("jarvis", "JWT_SECRET")] = "topsecret"
    assert secrets_store.resolve("keyring:JWT_SECRET") == "topsecret"
    assert secrets_store.resolve("plain-value") == "plain-value"  # non-sentinel passthrough


def test_resolve_returns_empty_on_keyring_failure(kr):
    kr.fail = True
    assert secrets_store.resolve("keyring:JWT_SECRET") == ""  # no crash, reads as unset


def test_settings_validator_resolves_sentinel(kr):
    kr.store[("jarvis", "JWT_SECRET")] = "resolved-secret"
    s = config.Settings(jwt_secret="keyring:JWT_SECRET")
    assert s.jwt_secret == "resolved-secret"  # sentinel never leaks past load


# --- migration ---------------------------------------------------------------


def test_migrate_is_idempotent(kr, monkeypatch, clean_environ, tmp_path):
    secrets_store.register_secret_keys(["TEST_SECRET_KEY"])
    env = tmp_path / ".env"
    env.write_text("TEST_SECRET_KEY=plainval\nOLLAMA_MODEL=llama\n", encoding="utf-8")
    monkeypatch.setattr(envfile, "ENV_PATH", env)
    _flag(monkeypatch, True)

    first = secrets_store.migrate()
    assert first == ["TEST_SECRET_KEY"]
    assert "TEST_SECRET_KEY=keyring:TEST_SECRET_KEY" in env.read_text(encoding="utf-8")
    assert kr.store[("jarvis", "TEST_SECRET_KEY")] == "plainval"
    assert "OLLAMA_MODEL=llama" in env.read_text(encoding="utf-8")  # non-secret untouched

    assert secrets_store.migrate() == []  # already a sentinel -> nothing to do
