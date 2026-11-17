"""Tests for the /setup API — always against a tmp .env, never the real one."""

import asyncio
import os
from functools import lru_cache

import pytest
from fastapi import HTTPException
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
        assert before["llm"]["provider"] == "ollama"
        assert before["llm"]["model"] == "ollama_chat/llama3.1:8b"
        assert before["connection"] == {"origin": "local", "remote_restrictions": False}
        assert before["approvals"] == {"enabled": True}
        assert before["ollama"]["reachable"] is False  # base_url points at a closed port
        assert before["github"]["configured"] is True
        assert before["email"]["configured"] is False  # password set but no address
        client.post("/setup/secure", json={"new_password": "hunter2hunter2"}, headers=auth_headers)
        after = client.get("/setup/status", headers=auth_headers).json()
    assert after["needs_onboarding"] is False


def test_status_reports_tunnel_origin(setup_env, monkeypatch):
    # Remote access requires completed local setup. Use the same isolated,
    # secured settings for authentication and the status response.
    settings = config.Settings(
        _env_file=setup_env,
        jarvis_password="test-secure-password",
        jwt_secret="test-secure-jwt-secret-for-tunnel-status",
    )
    monkeypatch.setitem(main.app.dependency_overrides, get_settings, lambda: settings)
    monkeypatch.setattr(setup_api, "get_settings", lambda: settings)
    headers = {
        "Authorization": f"Bearer {create_access_token(settings)}",
        "CF-Connecting-IP": "203.0.113.10",
    }
    with TestClient(main.app) as client:
        response = client.get("/setup/status", headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["connection"] == {"origin": "tunnel", "remote_restrictions": True}


# --- Installer jobs (monkeypatched runners only — no real downloads) ---------


@pytest.fixture(autouse=True)
def clear_jobs():
    setup_api._JOBS.clear()
    setup_api._TASKS.clear()
    yield
    setup_api._JOBS.clear()
    setup_api._TASKS.clear()


def test_install_unknown_name_404_and_requires_auth(setup_env, auth_headers):
    with TestClient(main.app) as client:
        assert client.post("/setup/install/status").status_code == 401
        resp = client.post("/setup/install/not-a-thing", headers=auth_headers)
    assert resp.status_code == 404


async def test_install_job_lifecycle(monkeypatch):
    release = asyncio.Event()

    async def fake_runner(job):
        setup_api._JOBS[job]["progress"] = 42.0
        setup_api._JOBS[job]["detail"] = "halfway-ish"
        await release.wait()

    monkeypatch.setitem(setup_api._RUNNERS, "kokoro_model", fake_runner)

    await setup_api.start_install("kokoro_model", user="admin")
    await asyncio.sleep(0)  # let the task start
    snap = (await setup_api.install_status(user="admin"))["jobs"]["kokoro_model"]
    assert snap == {"status": "running", "progress": 42.0, "detail": "halfway-ish"}

    with pytest.raises(HTTPException) as exc:
        await setup_api.start_install("kokoro_model", user="admin")
    assert exc.value.status_code == 409

    release.set()
    await setup_api._TASKS["kokoro_model"]
    snap = (await setup_api.install_status(user="admin"))["jobs"]["kokoro_model"]
    assert snap["status"] == "done"
    assert snap["progress"] == 100.0

    # Finished jobs can be re-run (e.g. retry after fixing the cause).
    await setup_api.start_install("kokoro_model", user="admin")
    release.set()
    await setup_api._TASKS["kokoro_model"]


async def test_install_job_error_captured(monkeypatch):
    async def failing_runner(job):
        raise RuntimeError("disk full")

    monkeypatch.setitem(setup_api._RUNNERS, "piper_voice", failing_runner)
    await setup_api.start_install("piper_voice", user="admin")
    await setup_api._TASKS["piper_voice"]
    snap = (await setup_api.install_status(user="admin"))["jobs"]["piper_voice"]
    assert snap["status"] == "error"
    assert "disk full" in snap["detail"]


async def test_ollama_runtime_install_needs_winget(monkeypatch):
    import shutil

    # winget absent -> friendly error instead of a cryptic FileNotFoundError.
    monkeypatch.setattr(shutil, "which", lambda name: None)
    await setup_api.start_install("ollama_runtime", user="admin")
    await setup_api._TASKS["ollama_runtime"]
    snap = (await setup_api.install_status(user="admin"))["jobs"]["ollama_runtime"]
    assert snap["status"] == "error"
    assert "winget" in snap["detail"]


async def test_two_jobs_run_concurrently(monkeypatch):
    release = asyncio.Event()

    async def slow_runner(job):
        await release.wait()

    monkeypatch.setitem(setup_api._RUNNERS, "kokoro_model", slow_runner)
    monkeypatch.setitem(setup_api._RUNNERS, "wakeword_model", slow_runner)

    await setup_api.start_install("kokoro_model", user="admin")
    await setup_api.start_install("wakeword_model", user="admin")
    await asyncio.sleep(0)
    jobs = (await setup_api.install_status(user="admin"))["jobs"]
    assert jobs["kokoro_model"]["status"] == "running"
    assert jobs["wakeword_model"]["status"] == "running"

    release.set()
    await asyncio.gather(*setup_api._TASKS.values())
    jobs = (await setup_api.install_status(user="admin"))["jobs"]
    assert {j["status"] for j in jobs.values()} == {"done"}


# --- Spotify OAuth ------------------------------------------------------------


async def test_spotify_connect_requires_creds(setup_env):
    # Sample tmp .env has no Spotify client id/secret.
    with pytest.raises(HTTPException) as exc:
        await setup_api.spotify_connect(user="admin")
    assert exc.value.status_code == 400


async def test_spotify_connect_writes_token_and_clears_cache(setup_env, monkeypatch):
    import tools.spotify as spotify_tool

    envfile.write_env_values({"SPOTIFY_CLIENT_ID": "cid", "SPOTIFY_CLIENT_SECRET": "csec"})
    setup_api.get_settings.cache_clear()
    spotify_tool._token_cache.update({"access_token": "stale", "expires_at": 0})
    monkeypatch.setattr(setup_api, "_spotify_oauth_flow", lambda s: "fresh-refresh-token")

    resp = await setup_api.spotify_connect(user="admin")
    assert resp == {"started": "spotify_oauth"}
    await setup_api._TASKS["spotify_oauth"]

    job = setup_api._JOBS["spotify_oauth"]
    assert job["status"] == "done"
    assert job["detail"] == "connected"
    lines = setup_env.read_text(encoding="utf-8").splitlines()
    assert "SPOTIFY_REFRESH_TOKEN=fresh-refresh-token" in lines
    assert spotify_tool._token_cache == {}
    # A fresh Settings() sees it, so the spotify tools work without restart.
    assert setup_api.get_settings().spotify_refresh_token == "fresh-refresh-token"


# --- Milestone AC: integration test endpoints, pairing, anthropic_model --------


def test_resolve_model_uses_anthropic_model_field():
    s = config.Settings(llm_provider="claude", anthropic_model="claude-haiku-4-5")
    assert agent._resolve_model(s) == "claude-haiku-4-5"


def test_resolve_model_uses_nvidia_model_field():
    s = config.Settings(llm_provider="nvidia", nvidia_model="meta/llama-3.3-70b-instruct")
    assert agent._resolve_model(s) == "nvidia_nim/meta/llama-3.3-70b-instruct"


def test_resolve_model_uses_groq_model_field():
    s = config.Settings(llm_provider="groq", groq_model="llama-3.3-70b-versatile")
    assert agent._resolve_model(s) == "groq/llama-3.3-70b-versatile"


def test_test_endpoint_unknown_and_auth(setup_env, auth_headers):
    with TestClient(main.app) as client:
        assert client.post("/setup/test/llm").status_code == 401
        assert client.post("/setup/test/nonsense", headers=auth_headers).status_code == 404


def test_test_llm_round_trip(setup_env, auth_headers, monkeypatch):
    import litellm

    calls = {}

    async def fake_acompletion(**kwargs):
        calls.update(kwargs)

    monkeypatch.setattr(litellm, "acompletion", fake_acompletion)
    with TestClient(main.app) as client:
        body = client.post("/setup/test/llm", headers=auth_headers).json()
    assert body["ok"] is True
    assert calls["max_tokens"] == 1
    assert calls["model"] in body["detail"]


def test_test_llm_reports_provider_error(setup_env, auth_headers, monkeypatch):
    import litellm

    async def bad_acompletion(**kwargs):
        raise RuntimeError("invalid x-api-key")

    monkeypatch.setattr(litellm, "acompletion", bad_acompletion)
    with TestClient(main.app) as client:
        body = client.post("/setup/test/llm", headers=auth_headers).json()
    assert body["ok"] is False
    assert "invalid x-api-key" in body["detail"]


def test_test_not_configured_integrations_fail_cleanly(setup_env, auth_headers):
    # Sample tmp .env has an app password but no gmail address, and no discord token.
    with TestClient(main.app) as client:
        for name in ("email", "discord", "homeassistant"):
            body = client.post(f"/setup/test/{name}", headers=auth_headers).json()
            assert body["ok"] is False
            assert "not configured" in body["detail"]


def test_telegram_pair_requires_token(setup_env, auth_headers):
    with TestClient(main.app) as client:
        resp = client.post("/setup/telegram/pair", headers=auth_headers)
    assert resp.status_code == 400


async def test_telegram_pair_writes_chat_id(setup_env, monkeypatch):
    import telegram as telegram_bridge

    envfile.write_env_values({"TELEGRAM_BOT_TOKEN": "123:abc"})
    setup_api.get_settings.cache_clear()

    calls = []

    async def fake_api(settings, method, payload, timeout=15.0):
        calls.append(payload)
        if payload.get("offset") == -1:  # backlog probe — one stale update
            return {"result": [{"update_id": 7, "message": {"chat": {"id": 999}}}]}
        assert payload["offset"] == 8  # stale update skipped
        return {"result": [{"update_id": 8, "message": {"chat": {"id": 42, "first_name": "M"}}}]}

    monkeypatch.setattr(telegram_bridge, "_api", fake_api)
    setup_api._JOBS["telegram_pair"] = {"status": "running", "progress": None, "detail": ""}
    await setup_api._run_telegram_pair("telegram_pair")

    assert "42" in setup_api._JOBS["telegram_pair"]["detail"]
    lines = setup_env.read_text(encoding="utf-8").splitlines()
    assert "TELEGRAM_CHAT_ID=42" in lines
