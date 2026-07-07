"""Tests for the /setup API — always against a tmp .env, never the real one."""

import os
from functools import lru_cache

import pytest
from fastapi.testclient import TestClient

import agent
import config
import envfile
import main
import setup_api
from auth import create_access_token
from config import get_settings

_SAMPLE = """\
# Jarvis test env
JARVIS_USERNAME=admin
JARVIS_PASSWORD=changeme
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://127.0.0.1:9
GITHUB_TOKEN=ghp_exampletoken1234
GMAIL_APP_PASSWORD=short
"""


@pytest.fixture
def setup_env(tmp_path, monkeypatch):
    env_path = tmp_path / ".env"
    env_path.write_text(_SAMPLE, encoding="utf-8")
    monkeypatch.setattr(envfile, "ENV_PATH", env_path)
    # litellm's import load_dotenv()ed the real .env into os.environ, and env
    # vars beat _env_file in pydantic-settings — strip Settings keys so the
    # tmp .env actually governs, and isolate the writer's environ sync.
    clean = {k: v for k, v in os.environ.items() if k.lower() not in config.Settings.model_fields}
    monkeypatch.setattr(os, "environ", clean)

    # lru_cache so PUT's get_settings.cache_clear() works on the fake too.
    @lru_cache
    def fake_get_settings():
        return config.Settings(_env_file=env_path)

    monkeypatch.setattr(setup_api, "get_settings", fake_get_settings)
    return env_path


@pytest.fixture
def auth_headers():
    # Same conftest gotcha as test_main.py: auth's Depends(get_settings)
    # captured the real config.get_settings, so sign with the real settings.
    return {"Authorization": f"Bearer {create_access_token(get_settings())}"}


def test_setup_routes_require_auth(setup_env):
    with TestClient(main.app) as client:
        assert client.get("/setup/config").status_code == 401
        assert client.get("/setup/status").status_code == 401
        assert client.put("/setup/config", json={"values": {}}).status_code == 401
        assert client.post("/setup/secure", json={"new_password": "longenough"}).status_code == 401


def test_get_config_masks_secrets(setup_env, auth_headers):
    with TestClient(main.app) as client:
        resp = client.get("/setup/config", headers=auth_headers)
    assert resp.status_code == 200
    fields = resp.json()["fields"]
    assert fields["llm_provider"] == {"value": "ollama", "secret": False, "restart_required": False}
    assert fields["github_token"]["value"] == "••••1234"
    assert fields["github_token"]["secret"] is True
    assert fields["gmail_app_password"]["value"] == "••••"  # < 8 chars: no hint
    assert fields["anthropic_api_key"]["value"] == ""  # unset: no mask at all
    # Password/JWT are not editable here — only via /setup/secure.
    assert "jarvis_password" not in fields
    assert "jwt_secret" not in fields


def test_put_unknown_field_rejected(setup_env, auth_headers):
    before = setup_env.read_text(encoding="utf-8")
    with TestClient(main.app) as client:
        resp = client.put(
            "/setup/config", json={"values": {"jwt_secret": "sneaky"}}, headers=auth_headers
        )
    assert resp.status_code == 422
    assert setup_env.read_text(encoding="utf-8") == before


def test_put_bad_type_rejected_before_write(setup_env, auth_headers):
    before = setup_env.read_text(encoding="utf-8")
    with TestClient(main.app) as client:
        resp = client.put(
            "/setup/config",
            json={"values": {"wakeword_threshold": "not-a-number"}},
            headers=auth_headers,
        )
    assert resp.status_code == 422
    assert setup_env.read_text(encoding="utf-8") == before


def test_put_then_get_reflects_write(setup_env, auth_headers):
    with TestClient(main.app) as client:
        resp = client.put(
            "/setup/config",
            json={"values": {"default_location": "Cleveland, OH"}},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert resp.json() == {"saved": ["default_location"], "restart_required": []}
        got = client.get("/setup/config", headers=auth_headers)
    assert got.json()["fields"]["default_location"]["value"] == "Cleveland, OH"
    lines = setup_env.read_text(encoding="utf-8").splitlines()
    assert "DEFAULT_LOCATION=Cleveland, OH" in lines
    assert lines[0] == "# Jarvis test env"  # comments survive


def test_put_serializes_bool_and_list(setup_env, auth_headers):
    with TestClient(main.app) as client:
        resp = client.put(
            "/setup/config",
            json={
                "values": {
                    "briefing_enabled": True,
                    "cors_origins": ["http://localhost:3000", "http://jarvis.local"],
                }
            },
            headers=auth_headers,
        )
    assert resp.json()["restart_required"] == ["briefing_enabled", "cors_origins"]
    lines = setup_env.read_text(encoding="utf-8").splitlines()
    assert "BRIEFING_ENABLED=true" in lines
    fresh = config.Settings(_env_file=setup_env)
    assert fresh.cors_origins == ["http://localhost:3000", "http://jarvis.local"]


def test_put_llm_field_reruns_setup_llm(setup_env, auth_headers, monkeypatch):
    calls = []
    monkeypatch.setattr(agent, "setup_llm", lambda s: calls.append(s))
    with TestClient(main.app) as client:
        client.put(
            "/setup/config",
            json={"values": {"anthropic_api_key": "sk-ant-test-key-123"}},
            headers=auth_headers,
        )
        assert len(calls) == 1
        assert calls[0].anthropic_api_key == "sk-ant-test-key-123"
        client.put(
            "/setup/config", json={"values": {"default_location": "x"}}, headers=auth_headers
        )
    assert len(calls) == 1  # non-LLM field doesn't re-run it


def test_secure_writes_password_and_fresh_jwt_secret(setup_env, auth_headers):
    with TestClient(main.app) as client:
        resp = client.post(
            "/setup/secure", json={"new_password": "hunter2hunter2"}, headers=auth_headers
        )
    assert resp.status_code == 200
    assert resp.json() == {"relogin_required": True}
    lines = setup_env.read_text(encoding="utf-8").splitlines()
    assert "JARVIS_PASSWORD=hunter2hunter2" in lines
    secret = next(l for l in lines if l.startswith("JWT_SECRET=")).split("=", 1)[1]
    assert len(secret) == 64
    assert all(c in "0123456789abcdef" for c in secret)


def test_secure_rejects_short_password(setup_env, auth_headers):
    before = setup_env.read_text(encoding="utf-8")
    with TestClient(main.app) as client:
        resp = client.post("/setup/secure", json={"new_password": "short"}, headers=auth_headers)
    assert resp.status_code == 422
    assert setup_env.read_text(encoding="utf-8") == before


def test_status_needs_onboarding_flips_after_secure(setup_env, auth_headers):
    with TestClient(main.app) as client:
        before = client.get("/setup/status", headers=auth_headers).json()
        assert before["needs_onboarding"] is True
        assert before["ollama"]["reachable"] is False  # base_url points at a closed port
        assert before["github"]["configured"] is True
        assert before["email"]["configured"] is False  # password set but no address
        client.post("/setup/secure", json={"new_password": "hunter2hunter2"}, headers=auth_headers)
        after = client.get("/setup/status", headers=auth_headers).json()
    assert after["needs_onboarding"] is False
