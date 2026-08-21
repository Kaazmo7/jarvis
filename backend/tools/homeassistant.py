import httpx

from config import get_settings
import performance

_TIMEOUT_SECONDS = 10
_MAX_DEVICES = 60  # a big house has hundreds of entities — cap the listing

# Domains that represent something you'd actually control by voice, not the
# hundreds of sensor/automation/sun entities HA also exposes.
_CONTROLLABLE = ("light", "switch", "fan", "climate", "cover", "lock",
                 "media_player", "input_boolean")

_NOT_CONFIGURED = (
    "Home Assistant is not configured. Set HOMEASSISTANT_URL (e.g. "
    "http://homeassistant.local:8123) and HOMEASSISTANT_TOKEN (a long-lived "
    "access token from your HA profile page) in the Settings tab (or .env)."
)


def _config() -> tuple[str, str] | None:
    settings = get_settings()
    url = settings.homeassistant_url.rstrip("/")
    token = settings.homeassistant_token
    if not url or not token:
        return None
    return url, token


async def _request(method: str, path: str, token: str, base_url: str, **kwargs) -> httpx.Response:
    start = performance.started()
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.request(
                method, f"{base_url}{path}",
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, **kwargs,
            )
        resp.raise_for_status()
        return resp
    finally:
        performance.record("home_assistant", start)


def _friendly(entity: dict) -> str:
    name = entity.get("attributes", {}).get("friendly_name") or entity["entity_id"]
    return f"{name} — {entity['entity_id']} — {entity['state']}"


async def list_devices(domain: str = "") -> str:
    cfg = _config()
    if cfg is None:
        return _NOT_CONFIGURED
    base_url, token = cfg
    try:
        resp = await _request("GET", "/api/states", token, base_url)
        states = resp.json()
    except httpx.HTTPError as e:
        return f"Home Assistant error: {e}"

    wanted = (domain,) if domain else _CONTROLLABLE
    devices = [e for e in states if e["entity_id"].split(".", 1)[0] in wanted]
    if not devices:
        scope = f"in domain '{domain}'" if domain else "in the controllable domains"
        return f"No devices found {scope}."
    lines = [_friendly(e) for e in devices[:_MAX_DEVICES]]
    if len(devices) > _MAX_DEVICES:
        lines.append(f"... and {len(devices) - _MAX_DEVICES} more (narrow with a domain).")
    return "\n".join(lines)


async def discover_lights() -> list[dict]:
    """Return a clean, deterministic light inventory for the room layer."""
    cfg = _config()
    if cfg is None:
        return []
    base_url, token = cfg
    try:
        states = (await _request("GET", "/api/states", token, base_url)).json()
    except httpx.HTTPError:
        return []
    lights = []
    for entity in states:
        if not entity["entity_id"].startswith("light."):
            continue
        attrs = entity.get("attributes", {})
        name = str(attrs.get("friendly_name") or entity["entity_id"]).strip()
        lights.append({
            "id": entity["entity_id"], "name": name,
            "state": entity.get("state", "unknown"),
            "available": entity.get("state") not in {"unavailable", "unknown"},
            "brightness": attrs.get("brightness"),
            "color": attrs.get("rgb_color") or attrs.get("hs_color"),
            "aliases": sorted({name.lower(), entity["entity_id"].removeprefix("light.").replace("_", " ")}),
        })
    return sorted(lights, key=lambda light: light["name"].lower())


async def discover_room_status() -> list[dict]:
    """Normalize the small set of HA sensors useful on an ambient desk view."""
    cfg = _config()
    if cfg is None:
        return []
    base_url, token = cfg
    try:
        states = (await _request("GET", "/api/states", token, base_url)).json()
    except httpx.HTTPError:
        return []
    useful = {"occupancy", "motion", "illuminance", "door", "window", "temperature"}
    status = []
    for entity in states:
        domain = entity["entity_id"].split(".", 1)[0]
        attrs = entity.get("attributes", {})
        device_class = str(attrs.get("device_class", "")).lower()
        if domain not in {"sensor", "binary_sensor"} or device_class not in useful:
            continue
        status.append({
            "id": entity["entity_id"], "name": str(attrs.get("friendly_name") or entity["entity_id"]),
            "kind": device_class, "state": str(entity.get("state", "unknown")),
            "unit": str(attrs.get("unit_of_measurement", "")),
            "available": entity.get("state") not in {"unknown", "unavailable"},
        })
    return sorted(status, key=lambda item: (item["kind"], item["name"].lower()))


async def get_device_state(entity_id: str) -> str:
    cfg = _config()
    if cfg is None:
        return _NOT_CONFIGURED
    base_url, token = cfg
    try:
        resp = await _request("GET", f"/api/states/{entity_id}", token, base_url)
    except httpx.HTTPError as e:
        if isinstance(e, httpx.HTTPStatusError) and e.response.status_code == 404:
            return f"No device with entity_id '{entity_id}'. Use list_devices to see valid ids."
        return f"Home Assistant error: {e}"
    entity = resp.json()
    attrs = entity.get("attributes", {})
    lines = [_friendly(entity)]
    for key in ("brightness", "temperature", "current_temperature"):
        if key in attrs:
            lines.append(f"{key}: {attrs[key]}")
    return "\n".join(lines)


async def control_device(entity_id: str, action: str) -> str:
    cfg = _config()
    if cfg is None:
        return _NOT_CONFIGURED
    base_url, token = cfg
    service = {"on": "turn_on", "off": "turn_off", "toggle": "toggle"}.get(action.lower())
    if service is None:
        return f"Unknown action '{action}' — use 'on', 'off', or 'toggle'."
    try:
        # HA's generic homeassistant.* services dispatch to the entity's real
        # domain, so this one call works for lights, switches, fans, etc.
        await _request("POST", f"/api/services/homeassistant/{service}", token, base_url,
                       json={"entity_id": entity_id})
    except httpx.HTTPError as e:
        return f"Home Assistant error: {e}"
    return f"{entity_id}: {action}."


async def find_and_control(name: str | None, action: str) -> str:
    """Resolve a spoken/typed name (or None for "all lights/switches") against
    light/switch entities by friendly-name/entity_id substring and control
    every match. This is the zero-LLM voice/quick-command path
    (backend/quick_commands.py) — the model's own path goes list_devices then
    control_device(entity_id, ...) with an exact id, so this stays separate
    rather than folding fuzzy matching into control_device itself."""
    cfg = _config()
    if cfg is None:
        return _NOT_CONFIGURED
    base_url, token = cfg
    try:
        resp = await _request("GET", "/api/states", token, base_url)
        states = resp.json()
    except httpx.HTTPError as e:
        return f"Home Assistant error: {e}"

    candidates = [e for e in states if e["entity_id"].split(".", 1)[0] in ("light", "switch")]
    if name:
        needle = name.lower()
        candidates = [
            e for e in candidates
            if needle in e.get("attributes", {}).get("friendly_name", "").lower()
            or needle in e["entity_id"].lower()
        ]
    if not candidates:
        scope = f"matching '{name}'" if name else "to control"
        return f"No lights or switches found {scope}."

    service = {"on": "turn_on", "off": "turn_off", "toggle": "toggle"}[action]
    candidates = candidates[:_MAX_DEVICES]
    for e in candidates:
        try:
            await _request("POST", f"/api/services/homeassistant/{service}", token, base_url,
                           json={"entity_id": e["entity_id"]})
        except httpx.HTTPError as exc:
            return f"Home Assistant error: {exc}"
    names = ", ".join(e.get("attributes", {}).get("friendly_name") or e["entity_id"] for e in candidates)
    return f"{action.capitalize()}: {names}."


async def set_temperature(entity_id: str, temperature: float) -> str:
    cfg = _config()
    if cfg is None:
        return _NOT_CONFIGURED
    base_url, token = cfg
    try:
        await _request("POST", "/api/services/climate/set_temperature", token, base_url,
                       json={"entity_id": entity_id, "temperature": temperature})
    except httpx.HTTPError as e:
        return f"Home Assistant error: {e}"
    return f"{entity_id}: temperature set to {temperature}."


async def set_brightness(entity_id: str, brightness_pct: int) -> str:
    cfg = _config()
    if cfg is None:
        return _NOT_CONFIGURED
    base_url, token = cfg
    brightness_pct = max(0, min(100, int(brightness_pct)))
    try:
        await _request("POST", "/api/services/light/turn_on", token, base_url,
                       json={"entity_id": entity_id, "brightness_pct": brightness_pct})
    except httpx.HTTPError as e:
        return f"Home Assistant error: {e}"
    return f"{entity_id}: brightness set to {brightness_pct}%."


async def set_scene_light_state(
    name: str | None, action: str, brightness_pct: int | None = None, rgb_color: str = ""
) -> str:
    """Run a deterministic scene light action on every matching light/switch.

    This intentionally uses the same friendly-name matching as existing quick
    phrases, but sends one light.turn_on payload when a scene includes color or
    brightness. Non-light switches still receive their normal on/off command.
    """
    if action != "on" or (brightness_pct is None and not rgb_color):
        return await find_and_control(name, action)
    cfg = _config()
    if cfg is None:
        return _NOT_CONFIGURED
    base_url, token = cfg
    try:
        states = (await _request("GET", "/api/states", token, base_url)).json()
    except httpx.HTTPError as exc:
        return f"Home Assistant error: {exc}"
    needle = name.lower() if name else ""
    entities = [
        entity for entity in states
        if entity["entity_id"].split(".", 1)[0] in ("light", "switch")
        and (not needle or needle in entity.get("attributes", {}).get("friendly_name", "").lower()
             or needle in entity["entity_id"].lower())
    ][:_MAX_DEVICES]
    if not entities:
        return f"No lights or switches found {'matching ' + repr(name) if name else 'to control'}."
    color = [int(value.strip()) for value in rgb_color.split(",")] if rgb_color else None
    for entity in entities:
        is_light = entity["entity_id"].startswith("light.")
        payload = {"entity_id": entity["entity_id"]}
        if is_light and brightness_pct is not None:
            payload["brightness_pct"] = brightness_pct
        if is_light and color:
            payload["rgb_color"] = color
        try:
            await _request(
                "POST", "/api/services/light/turn_on" if is_light else "/api/services/homeassistant/turn_on",
                token, base_url, json=payload,
            )
        except httpx.HTTPError as exc:
            return f"Home Assistant error: {exc}"
    details = []
    if brightness_pct is not None:
        details.append(f"{brightness_pct}%")
    if color:
        details.append("color")
    return f"On ({', '.join(details)}): " + ", ".join(
        entity.get("attributes", {}).get("friendly_name") or entity["entity_id"] for entity in entities
    ) + "."
