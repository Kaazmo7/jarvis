from fastapi.testclient import TestClient

import agent
import main
from auth import create_access_token
from config import get_settings


def test_health_no_auth_required():
    with TestClient(main.app) as client:
        resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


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
    assert resp.json() == {"status": "ok"}


def test_chat_with_valid_token_calls_agent(monkeypatch):
    async def fake_chat(message, session_id):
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
