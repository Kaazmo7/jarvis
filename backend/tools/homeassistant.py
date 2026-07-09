import httpx

from config import get_settings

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
    async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
        resp = await client.request(
            method, f"{base_url}{path}",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            **kwargs,
        )
    resp.raise_for_status()
    return resp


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
