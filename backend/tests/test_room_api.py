from fastapi.testclient import TestClient

import main
from auth import create_access_token
from config import get_settings
from tools import homeassistant


def _auth():
    return {"Authorization": f"Bearer {create_access_token(get_settings())}"}


def test_room_lights_and_direct_toggle(monkeypatch):
    async def fake_discover():
        return [{"id": "light.desk", "name": "Desk", "state": "off", "available": True,
                 "brightness": None, "color": None, "aliases": ["desk"]}]

    calls = []

    async def fake_control(entity_id, action):
        calls.append((entity_id, action))
        return f"{entity_id}: {action}."

    monkeypatch.setattr(homeassistant, "discover_lights", fake_discover)
    monkeypatch.setattr(homeassistant, "control_device", fake_control)

    with TestClient(main.app) as client:
        inventory = client.get("/room/lights", headers=_auth())
        assert inventory.status_code == 200
        assert inventory.json()["lights"][0]["id"] == "light.desk"

        changed = client.post("/room/lights/light.desk/on", headers=_auth())
        assert changed.status_code == 200
        assert calls == [("light.desk", "on")]


def test_room_toggle_rejects_non_light_entity():
    with TestClient(main.app) as client:
        response = client.post("/room/lights/switch.desk/on", headers=_auth())
    assert response.status_code == 400
