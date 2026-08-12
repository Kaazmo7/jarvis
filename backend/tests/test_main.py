import asyncio

import pyotp
from fastapi.testclient import TestClient

import agent
import main
import memory
from auth import create_access_token
from config import Settings, get_settings
from ratelimit import limiter


def test_health_no_auth_required():
    with TestClient(main.app) as client:
        resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"  # Milestone AQ adds version/build_date fields


def test_chat_rejects_missing_token():
    with TestClient(main.app) as client:
        resp = client.post("/chat", json={"message": "hi"})
    assert resp.status_code == 401


def test_chat_rejects_invalid_token():
    with TestClient(main.app) as client:
        resp = client.post(
            "/chat", json={"message": "hi"}, headers={"Authorization": "Bearer garbage"}
        )
    assert resp.status_code == 401


def test_login_rate_limited_after_five_attempts():
    with TestClient(main.app) as client:
        for _ in range(5):
            resp = client.post(
                "/auth/login", data={"username": "x", "password": "wrong"}
            )
            assert resp.status_code == 401
        resp = client.post("/auth/login", data={"username": "x", "password": "wrong"})
    assert resp.status_code == 429


def _fake_out_dir(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<h1>index</h1>")
    (tmp_path / "login.html").write_text("<h1>login</h1>")
    (tmp_path / "404.html").write_text("<h1>not found</h1>")
    monkeypatch.setattr(main, "_FRONTEND_OUT", tmp_path)


def test_static_root_serves_index(tmp_path, monkeypatch):
    _fake_out_dir(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        resp = client.get("/")
    assert resp.status_code == 200
    assert resp.text == "<h1>index</h1>"


def test_static_html_fallback(tmp_path, monkeypatch):
    _fake_out_dir(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        resp = client.get("/login")
    assert resp.status_code == 200
    assert resp.text == "<h1>login</h1>"


def test_static_unknown_path_serves_404_page(tmp_path, monkeypatch):
    _fake_out_dir(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        resp = client.get("/nonexistent")
    assert resp.status_code == 404
    assert resp.text == "<h1>not found</h1>"


def test_static_traversal_stays_inside_out_dir(tmp_path, monkeypatch):
    _fake_out_dir(tmp_path, monkeypatch)
    (tmp_path.parent / "secret.txt").write_text("secret")
    with TestClient(main.app) as client:
        resp = client.get("/../secret.txt")
    assert resp.status_code == 404
    assert "secret" not in resp.text


def test_api_routes_win_over_static(tmp_path, monkeypatch):
    _fake_out_dir(tmp_path, monkeypatch)
    (tmp_path / "health.html").write_text("<h1>shadowed</h1>")
    with TestClient(main.app) as client:
        resp = client.get("/health")
    assert resp.json()["status"] == "ok"  # the API route wins over the static file


def test_chat_with_valid_token_calls_agent(monkeypatch):
    async def fake_chat(message, session_id, remote=False, origin="local"):
        return agent.ChatResult(session_id=session_id, reply="ack")

    monkeypatch.setattr(agent, "chat", fake_chat)

    # NOTE: auth.get_current_user's dependency is `Depends(get_settings)`, which
    # captured the real config.get_settings function object at module-import
    # time — patching the *name* via the isolated_db fixture doesn't change what
    # that dependency calls. This still works because both sides (this token's
    # creation, and the dependency's real, unpatched get_settings()) read the
    # same real .env's JWT_SECRET/JWT_ALGORITHM, so the secret matches on both
    # sides even though only one path is patched.
    token = create_access_token(get_settings())

    with TestClient(main.app) as client:
        resp = client.post(
            "/chat", json={"message": "hi"}, headers={"Authorization": f"Bearer {token}"}
        )
    assert resp.status_code == 200
    assert resp.json()["response"] == "ack"


def test_chat_history_rejects_missing_token():
    with TestClient(main.app) as client:
        resp = client.get("/chat/history")
    assert resp.status_code == 401


def test_chat_history_returns_main_session_messages():
    asyncio.run(memory.save_message(main.DEFAULT_SESSION_ID, "user", "hello"))
    asyncio.run(memory.save_message(main.DEFAULT_SESSION_ID, "assistant", "hi there"))
    asyncio.run(memory.save_message("other-session", "user", "not shown"))

    token = create_access_token(get_settings())  # see JWT note above
    with TestClient(main.app) as client:
        resp = client.get("/chat/history", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    messages = resp.json()["messages"]
    assert [(m["role"], m["content"]) for m in messages] == [
        ("user", "hello"),
        ("assistant", "hi there"),
    ]
    assert all(m["created_at"] for m in messages)


# --- 2FA login (Milestone J) -------------------------------------------------
# login() reads settings via Depends(get_settings); a FastAPI dependency override
# injects a Settings with a known TOTP secret. The rate limiter is disabled so
# these extra login attempts don't collide with the rate-limit test's bucket.


def test_login_requires_valid_totp_when_enabled():
    secret = pyotp.random_base32()
    test_settings = Settings(jarvis_username="admin", jarvis_password="pw123456", totp_secret=secret)
    main.app.dependency_overrides[get_settings] = lambda: test_settings
    limiter.enabled = False
    try:
        with TestClient(main.app) as client:
            creds = {"username": "admin", "password": "pw123456"}
            # Right password, no code — rejected.
            assert client.post("/auth/login", data=creds).status_code == 401
            # Wrong code — rejected.
            assert client.post("/auth/login", data={**creds, "totp": "000000"}).status_code == 401
            # Valid rolling code — accepted.
            ok = client.post("/auth/login", data={**creds, "totp": pyotp.TOTP(secret).now()})
            assert ok.status_code == 200
            assert "access_token" in ok.json()
    finally:
        main.app.dependency_overrides.clear()
        limiter.enabled = True


def test_login_ignores_totp_when_secret_blank():
    test_settings = Settings(jarvis_username="admin", jarvis_password="pw123456", totp_secret="")
    main.app.dependency_overrides[get_settings] = lambda: test_settings
    limiter.enabled = False
    try:
        with TestClient(main.app) as client:
            resp = client.post("/auth/login", data={"username": "admin", "password": "pw123456"})
            assert resp.status_code == 200
    finally:
        main.app.dependency_overrides.clear()
        limiter.enabled = True


def test_remote_login_rejects_default_bootstrap_credentials():
    # Fresh-install credentials are only a local setup mechanism.  The tunnel
    # must never accept them, even before the user has changed the password.
    test_settings = Settings(
        jarvis_username="admin",
        jarvis_password="changeme",
        jwt_secret="dev-secret-change-before-exposing-to-network",
    )
    main.app.dependency_overrides[get_settings] = lambda: test_settings
    limiter.enabled = False
    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/auth/login",
                data={"username": "admin", "password": "changeme"},
                headers={"CF-Connecting-IP": "203.0.113.1"},
            )
        assert response.status_code == 403
    finally:
        main.app.dependency_overrides.clear()
        limiter.enabled = True


def test_remote_access_rejects_a_token_forged_with_default_jwt_secret():
    test_settings = Settings(
        jarvis_username="admin",
        jarvis_password="changeme",
        jwt_secret="dev-secret-change-before-exposing-to-network",
    )
    main.app.dependency_overrides[get_settings] = lambda: test_settings
    limiter.enabled = False
    try:
        forged = create_access_token(test_settings)
        with TestClient(main.app) as client:
            response = client.get(
                "/me",
                headers={
                    "Authorization": f"Bearer {forged}",
                    "CF-Connecting-IP": "203.0.113.1",
                },
            )
        assert response.status_code == 403
    finally:
        main.app.dependency_overrides.clear()
        limiter.enabled = True


def test_local_login_allows_initial_setup_credentials():
    test_settings = Settings(
        jarvis_username="admin",
        jarvis_password="changeme",
        jwt_secret="dev-secret-change-before-exposing-to-network",
    )
    main.app.dependency_overrides[get_settings] = lambda: test_settings
    limiter.enabled = False
    try:
        with TestClient(main.app) as client:
            response = client.post("/auth/login", data={"username": "admin", "password": "changeme"})
        assert response.status_code == 200
    finally:
        main.app.dependency_overrides.clear()
        limiter.enabled = True
