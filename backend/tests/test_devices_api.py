"""Milestone F — device-token provisioning API + /device socket revocation."""

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import main
from auth import create_access_token
from config import get_settings


def _auth():
    # Same real-.env caveat as test_main.py — get_current_user captured the
    # unpatched get_settings at import time, and both sign/verify with the real
    # JWT_SECRET.
    return {"Authorization": f"Bearer {create_access_token(get_settings())}"}


def test_create_lists_and_revokes_device():
    with TestClient(main.app) as client:
        created = client.post("/devices", json={"name": "living room"}, headers=_auth())
        assert created.status_code == 200
        body = created.json()
        assert body["name"] == "living room"
        assert body["token"]  # the JWT, shown once
        device_id = body["id"]

        listed = client.get("/devices", headers=_auth()).json()
        assert any(d["id"] == device_id and d["name"] == "living room" for d in listed)
        # the raw token is never returned by GET
        assert all("token" not in d for d in listed)

        assert client.delete(f"/devices/{device_id}", headers=_auth()).status_code == 200
        assert client.delete(f"/devices/{device_id}", headers=_auth()).status_code == 404


def test_create_device_requires_auth():
    with TestClient(main.app) as client:
        assert client.post("/devices", json={"name": "x"}).status_code == 401


def test_device_token_connects_then_rejected_after_revoke():
    with TestClient(main.app) as client:
        token = client.post("/devices", json={"name": "pi"}, headers=_auth()).json()["token"]
        device_id = client.get("/devices", headers=_auth()).json()[0]["id"]

        # A valid device token completes the handshake.
        with client.websocket_connect(f"/device?token={token}") as ws:
            ws.send_json({"type": "hello", "capabilities": ["speaker"]})
            ws.send_json({"type": "nonsense"})  # sync point — proves the socket is live
            assert ws.receive_json()["type"] == "error"

        # Revoke, and the same token is now refused before accept (close 1008).
        client.delete(f"/devices/{device_id}", headers=_auth())
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect(f"/device?token={token}"):
                pass
        assert exc.value.code == 1008
