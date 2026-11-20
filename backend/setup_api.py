"""/setup API — config editing, integration status (Settings tab + onboarding wizard).

Every route requires auth (same get_current_user dependency as the rest of the
app). Secrets are write-only through this API: GET returns a mask, and the
frontend only sends a secret key in PUT when the user typed a new value.
JARVIS_PASSWORD and JWT_SECRET are deliberately not editable via /setup/config —
they only change together through POST /setup/secure.
"""

import asyncio
import base64
import io
import os
import json
import secrets
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

import httpx
import pyotp
import qrcode
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError

import agent
import envfile
import local_voice
import secrets_store
import voice
from auth import get_current_user
from config import Settings, get_settings
from ratelimit import came_via_tunnel

router = APIRouter(prefix="/setup", tags=["setup"])


@dataclass(frozen=True)
class _FieldMeta:
    secret: bool = False
    restart_required: bool = False


# Allowlist of Settings fields editable through this API. restart_required
# marks fields whose only consumer runs at startup (lifespan / middleware).
_FIELDS: dict[str, _FieldMeta] = {
    # Security — read per-request via get_settings(), so NOT restart_required
    "remote_tool_restrictions": _FieldMeta(),
    "taint_tool_restrictions": _FieldMeta(),
    "terminal_enabled": _FieldMeta(restart_required=True),
    # Milestone AP — run_code python sandbox tier (off | docker); read per call
    "code_sandbox": _FieldMeta(),
    # Milestone AR — the one-time secret migration runs at startup, so a restart
    # is what moves existing plaintext secrets into the credential store
    "secrets_in_keyring": _FieldMeta(restart_required=True),
    # LLM
    "llm_provider": _FieldMeta(),
    "anthropic_api_key": _FieldMeta(secret=True),
    "anthropic_model": _FieldMeta(),
    "openai_api_key": _FieldMeta(secret=True),
    "google_api_key": _FieldMeta(secret=True),
    "ollama_base_url": _FieldMeta(),
    "ollama_model": _FieldMeta(),
    "ollama_vision_model": _FieldMeta(),
    "ollama_num_ctx": _FieldMeta(),
    "nvidia_api_key": _FieldMeta(secret=True),
    "nvidia_model": _FieldMeta(),
    "groq_api_key": _FieldMeta(secret=True),
    "groq_model": _FieldMeta(),
    # Milestone AB — semantic memory: enabling backfills at startup (restart);
    # embedding_model is pulled through the Ollama installer like the others
    "semantic_memory_enabled": _FieldMeta(restart_required=True),
    "embedding_model": _FieldMeta(),
    # Email
    "gmail_email": _FieldMeta(),
    "gmail_app_password": _FieldMeta(secret=True),
    # Calendar — Radicale is started (or not) in lifespan
    "calendar_password": _FieldMeta(secret=True, restart_required=True),
    "calendar_port": _FieldMeta(restart_required=True),
    # File search
    "file_search_root": _FieldMeta(),
    # Weather
    "default_location": _FieldMeta(),
    # Spotify
    "spotify_client_id": _FieldMeta(),
    "spotify_client_secret": _FieldMeta(secret=True),
    "spotify_refresh_token": _FieldMeta(secret=True),
    # GitHub
    "github_token": _FieldMeta(secret=True),
    "github_default_repo": _FieldMeta(),
    # Discord
    "discord_bot_token": _FieldMeta(secret=True),
    "discord_default_channel_id": _FieldMeta(),
    # Telegram bridge — the poll loop is started (or not) in lifespan;
    # chat_id is read per-message, no restart needed
    "telegram_bot_token": _FieldMeta(secret=True, restart_required=True),
    "telegram_chat_id": _FieldMeta(),
    # Home Assistant
    "homeassistant_url": _FieldMeta(),
    "homeassistant_token": _FieldMeta(secret=True),
    # Image generation
    "image_gen_model": _FieldMeta(),
    # Autonomous tasks — task_planning_enabled is read per task launch, no restart
    "task_timeout_seconds": _FieldMeta(),
    "task_planning_enabled": _FieldMeta(),
    # Milestone AQ — update check; both read per loop tick, no restart
    "update_check_enabled": _FieldMeta(),
    "update_manifest_url": _FieldMeta(),
    # Backups — the loop is created (or not) in lifespan, dir read at startup
    "backup_enabled": _FieldMeta(restart_required=True),
    "backup_dir": _FieldMeta(restart_required=True),
    # Briefings — scheduler task is created (or not) in lifespan
    "briefing_enabled": _FieldMeta(restart_required=True),
    "briefing_time": _FieldMeta(restart_required=True),
    # Sleep-time memory — loop created (or not) in lifespan; idle threshold
    # read per-iteration via get_settings(), no restart needed
    "sleep_memory_enabled": _FieldMeta(restart_required=True),
    "sleep_memory_idle_minutes": _FieldMeta(),
    # Heartbeat — loop created (or not) in lifespan; interval read per cycle
    "heartbeat_enabled": _FieldMeta(restart_required=True),
    "heartbeat_interval_minutes": _FieldMeta(),
    # Announcements — read at the /device handshake; applies to new connections
    "announce_enabled": _FieldMeta(),
    # Voice wake-word tuning
    "wakeword_threshold": _FieldMeta(),
    "wakeword_model": _FieldMeta(restart_required=True),
    "wakeword_verifier_threshold": _FieldMeta(restart_required=True),
    "silence_rms_threshold": _FieldMeta(),
    "silence_frames_to_stop": _FieldMeta(),
    "voice_sentence_min_chars": _FieldMeta(),
    "max_command_frames": _FieldMeta(),
    # Native always-on local voice — the loop is started (or not) in lifespan
    "local_voice_enabled": _FieldMeta(restart_required=True),
    "local_voice_muted": _FieldMeta(),
    "tts_voice": _FieldMeta(),
    "custom_piper_model": _FieldMeta(),
    "audio_input_device": _FieldMeta(restart_required=True),
    "audio_output_device": _FieldMeta(restart_required=True),
    # Barge-in — read per-frame via get_settings(), no restart needed
    "bargein_enabled": _FieldMeta(),
    "bargein_threshold": _FieldMeta(),
    "bare_stop_enabled": _FieldMeta(),
    # Follow-up window — read per-frame, no restart needed
    "followup_window_seconds": _FieldMeta(),
    # CORS middleware is configured at import time
    "cors_origins": _FieldMeta(restart_required=True),
}

# Milestone AR — tell secrets_store which env keys are secret-classed (it seeds
# the always-secret JARVIS_PASSWORD/JWT_SECRET/TOTP_SECRET itself). Done here so
# the secret registry has one source of truth (_FieldMeta.secret).
secrets_store.register_secret_keys(name.upper() for name, meta in _FIELDS.items() if meta.secret)

_LLM_FIELDS = {
    "llm_provider",
    "anthropic_api_key",
    "anthropic_model",
    "openai_api_key",
    "google_api_key",
    "ollama_base_url",
    "ollama_model",
    "ollama_vision_model",
    "ollama_num_ctx",
    "nvidia_api_key",
    "nvidia_model",
    "groq_api_key",
    "groq_model",
}

_PROVIDER_KEY_FIELDS = {
    "claude": "anthropic_api_key",
    "openai": "openai_api_key",
    "gemini": "google_api_key",
    "nvidia": "nvidia_api_key",
    "groq": "groq_api_key",
}


def _mask(value: str) -> str:
    """Never echo a stored secret back; a last-4 hint only when it's long
    enough that the hint gives nothing usable away."""
    if not value:
        return ""
    if len(value) >= 8:
        return "••••" + value[-4:]
    return "••••"


def _serialize(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return json.dumps(value)
    return str(value)


class ConfigUpdate(BaseModel):
    values: dict[str, Any]


class SecureRequest(BaseModel):
    new_password: str = Field(min_length=8)


@router.get("/config")
async def get_config(user: Annotated[str, Depends(get_current_user)]) -> dict:
    settings = get_settings()
    fields = {}
    for name, meta in _FIELDS.items():
        raw = getattr(settings, name)
        fields[name] = {
            "value": _mask(raw) if meta.secret else raw,
            "secret": meta.secret,
            "restart_required": meta.restart_required,
        }
    return {"fields": fields}


@router.put("/config")
async def put_config(req: ConfigUpdate, user: Annotated[str, Depends(get_current_user)]) -> dict:
    unknown = sorted(set(req.values) - set(_FIELDS))
    if unknown:
        raise HTTPException(status_code=422, detail=f"Unknown fields: {unknown}")

    # Type-check the merged result before touching the file, so a bad value
    # never lands in .env.
    merged = get_settings().model_dump()
    merged.update(req.values)
    try:
        validated = Settings.model_validate(merged)
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=str(e))

    envfile.write_env_values(
        {name.upper(): _serialize(getattr(validated, name)) for name in req.values}
    )
    get_settings.cache_clear()

    if _LLM_FIELDS & set(req.values):
        agent.setup_llm(get_settings())

    return {
        "saved": sorted(req.values),
        "restart_required": sorted(n for n in req.values if _FIELDS[n].restart_required),
    }


@router.post("/secure")
async def secure(req: SecureRequest, user: Annotated[str, Depends(get_current_user)]) -> dict:
    envfile.write_env_values(
        {
            "JARVIS_PASSWORD": req.new_password,
            "JWT_SECRET": secrets.token_hex(32),
        }
    )
    get_settings.cache_clear()
    # Existing tokens were signed with the old secret — the frontend re-logins
    # silently with the password it still holds in state.
    return {"relogin_required": True}


def _model_pulled(names: list[str], wanted: str) -> bool:
    """`llava` matches `llava:latest`, but an explicit tag must match exactly."""
    return any(n == wanted or (":" not in wanted and n.split(":")[0] == wanted) for n in names)


def _playwright_chromium_installed() -> bool:
    root = Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"
    return root.exists() and any(root.glob("chromium-*"))


def _safe(check) -> bool:
    try:
        return bool(check())
    except Exception:
        return False


@router.get("/status")
async def setup_status(
    request: Request,
    user: Annotated[str, Depends(get_current_user)],
) -> dict:
    settings = get_settings()
    connection_origin = "tunnel" if came_via_tunnel(request.headers) else "local"

    # Same default-credentials check as main.py's startup warning.
    needs_onboarding = (
        settings.jarvis_password == Settings.model_fields["jarvis_password"].default
        or settings.jwt_secret == Settings.model_fields["jwt_secret"].default
    )

    ollama: dict[str, Any] = {
        "reachable": False,
        "chat_model_pulled": False,
        "vision_model_pulled": False,
    }
    try:
        async with httpx.AsyncClient(timeout=1.5) as client:
            resp = await client.get(f"{settings.ollama_base_url.rstrip('/')}/api/tags")
            names = [m.get("name", "") for m in resp.json().get("models", [])]
            ollama = {
                "reachable": True,
                "chat_model_pulled": _model_pulled(names, settings.ollama_model),
                "vision_model_pulled": _model_pulled(names, settings.ollama_vision_model),
            }
    except Exception:
        pass

    key_field = _PROVIDER_KEY_FIELDS.get(settings.llm_provider)
    return {
        "needs_onboarding": needs_onboarding,
        "llm": {
            "provider": settings.llm_provider,
            "model": agent._resolve_model(settings),
            "credentials": True if key_field is None else bool(getattr(settings, key_field)),
        },
        "connection": {
            "origin": connection_origin,
            "remote_restrictions": (
                connection_origin == "tunnel" and settings.remote_tool_restrictions
            ),
        },
        # Host-mutating ToolDefs always pause for approval; this is deliberately
        # read-only status, not a runtime switch.
        "approvals": {"enabled": bool(agent._APPROVAL_REQUIRED)},
        "ollama": ollama,
        "email": {"configured": bool(settings.gmail_email and settings.gmail_app_password)},
        "github": {"configured": bool(settings.github_token)},
        "discord": {"configured": bool(settings.discord_bot_token)},
        "telegram": {
            "configured": bool(settings.telegram_bot_token),
            "paired": bool(settings.telegram_chat_id),
        },
        "homeassistant": {"configured": bool(settings.homeassistant_url and settings.homeassistant_token)},
        "code_sandbox": {"enabled": settings.code_sandbox == "docker"},
        "spotify": {
            "credentials": bool(settings.spotify_client_id and settings.spotify_client_secret),
            "connected": bool(settings.spotify_refresh_token),
        },
        "calendar": {"configured": bool(settings.calendar_password)},
        "weather": {"configured": bool(settings.default_location)},
        "twofa": {"enabled": bool(settings.totp_secret)},
        "voice": {
            "piper": _safe(voice._PIPER_MODEL_PATH.exists),
            "kokoro": _safe(
                lambda: voice._KOKORO_MODEL_PATH.exists() and voice._KOKORO_VOICES_PATH.exists()
            ),
            "wakeword": _safe(voice.wakeword_ready),
            "local": local_voice.status(),
        },
        "playwright": {"chromium": _safe(_playwright_chromium_installed)},
    }


# --- One-click installers ----------------------------------------------------
# In-memory job table, same convention as agent._PENDING: lost on restart,
# which is fine — a restarted backend just shows no running jobs.
_JOBS: dict[str, dict[str, Any]] = {}
_TASKS: dict[str, asyncio.Task] = {}  # keep refs so fire-and-forget tasks aren't GC'd


async def _install_ollama_model(job: str) -> None:
    settings = get_settings()
    model = getattr(settings, job)  # job name == the Settings field name
    async with httpx.AsyncClient(timeout=None) as client:
        async with client.stream(
            "POST", f"{settings.ollama_base_url.rstrip('/')}/api/pull", json={"name": model}
        ) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line:
                    continue
                data = json.loads(line)
                if "error" in data:
                    raise RuntimeError(data["error"])
                _JOBS[job]["detail"] = data.get("status", "")
                total, completed = data.get("total"), data.get("completed")
                if total:
                    _JOBS[job]["progress"] = round(completed / total * 100, 1)


async def _install_subprocess(job: str, args: list[str]) -> None:
    """Indeterminate progress; detail follows the tool's own output lines."""
    proc = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
    )
    async for raw in proc.stdout:
        line = raw.decode(errors="replace").strip()
        if line:
            _JOBS[job]["detail"] = line
    code = await proc.wait()
    if code != 0:
        raise RuntimeError(f"exited with code {code}: {_JOBS[job]['detail']}")


async def _install_playwright(job: str) -> None:
    await _install_subprocess(job, [sys.executable, "-m", "playwright", "install", "chromium"])


async def _install_ollama_runtime(job: str) -> None:
    """Milestone AC follow-up — install the Ollama runtime via winget so the
    local-LLM onboarding path is guided end-to-end (not "go download it
    yourself"). winget installs Ollama per-user (no admin prompt) and its
    installer starts the server, so a reachability re-check picks it up. If
    winget is absent (pre-1809 Windows), say so instead of a cryptic error."""
    import shutil

    if not shutil.which("winget"):
        raise RuntimeError(
            "winget isn't available on this machine — install Ollama manually from ollama.com/download"
        )
    await _install_subprocess(
        job,
        [
            "winget", "install", "--id", "Ollama.Ollama", "-e",
            "--silent", "--disable-interactivity",
            "--accept-package-agreements", "--accept-source-agreements",
        ],
    )


async def _install_piper(job: str) -> None:
    await _install_subprocess(
        job,
        [
            sys.executable,
            "-m",
            "piper.download_voices",
            "--data-dir",
            str(voice._VOICE_MODELS_DIR),
            "en_US-lessac-medium",
        ],
    )


_KOKORO_FILES = [
    (
        voice._KOKORO_MODEL_PATH,
        "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx",
    ),
    (
        voice._KOKORO_VOICES_PATH,
        "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
    ),
]


async def _install_kokoro(job: str) -> None:
    voice._VOICE_MODELS_DIR.mkdir(exist_ok=True)
    async with httpx.AsyncClient(timeout=None, follow_redirects=True) as client:
        for i, (path, url) in enumerate(_KOKORO_FILES, 1):
            if path.exists():
                continue
            _JOBS[job]["detail"] = f"{path.name} ({i}/{len(_KOKORO_FILES)})"
            part = path.with_suffix(path.suffix + ".part")
            async with client.stream("GET", url) as resp:
                resp.raise_for_status()
                total = int(resp.headers.get("content-length", 0))
                done = 0
                with part.open("wb") as f:
                    async for chunk in resp.aiter_bytes():
                        f.write(chunk)
                        done += len(chunk)
                        if total:
                            _JOBS[job]["progress"] = round(done / total * 100, 1)
            os.replace(part, path)  # only a fully-downloaded file gets the real name


async def _install_wakeword(job: str) -> None:
    from openwakeword.utils import download_models

    _JOBS[job]["detail"] = "downloading hey_jarvis + shared preprocessing models"
    await asyncio.to_thread(
        download_models, model_names=["hey_jarvis"], target_directory=str(voice._VOICE_MODELS_DIR)
    )


async def _run_voice_check(job: str) -> None:
    """Milestone AC — record a few seconds from the configured input device and
    report peak RMS + wake-word score, so voice tuning stops being .env
    guesswork. Runs through the install-job machinery (start via
    POST /setup/install/voice_check, watch detail via /setup/install/status)."""
    import numpy as np
    import sounddevice as sd

    from local_voice import _parse_device

    settings = get_settings()
    seconds = 4
    _JOBS[job]["detail"] = "Listening for 4 seconds — say 'hey jarvis'"

    def record() -> np.ndarray:
        rec = sd.rec(
            int(seconds * voice.SAMPLE_RATE),
            samplerate=voice.SAMPLE_RATE,
            channels=1,
            dtype="int16",
            device=_parse_device(settings.audio_input_device),
        )
        sd.wait()
        return rec[:, 0]

    audio = await asyncio.to_thread(record)
    frames = [
        audio[i : i + voice.FRAME_SAMPLES]
        for i in range(0, len(audio) - voice.FRAME_SAMPLES + 1, voice.FRAME_SAMPLES)
    ]
    peak_rms = max(float(np.sqrt(np.mean(f.astype(np.float64) ** 2))) for f in frames)
    detail = f"peak RMS {peak_rms:.0f} (silence threshold {settings.silence_rms_threshold})"
    try:
        voice.reset_wakeword()
        score = max(float(voice.predict_wakeword(f)) for f in frames)
        voice.reset_wakeword()  # don't leave test audio in the live model's buffer
        detail += f"; wake-word score {score:.2f} (threshold {settings.wakeword_threshold})"
    except Exception as e:
        detail += f"; wake-word model unavailable ({e})"
    _JOBS[job]["detail"] = detail


_RUNNERS = {
    "ollama_model": _install_ollama_model,
    "ollama_vision_model": _install_ollama_model,
    "embedding_model": _install_ollama_model,  # Milestone AB — pull nomic-embed-text
    "ollama_runtime": _install_ollama_runtime,
    "playwright_chromium": _install_playwright,
    "piper_voice": _install_piper,
    "kokoro_model": _install_kokoro,
    "wakeword_model": _install_wakeword,
    "voice_check": _run_voice_check,
}


async def _run_job(name: str, runner) -> None:
    try:
        await runner(name)
    except Exception as e:
        _JOBS[name].update(status="error", detail=str(e) or type(e).__name__)
    else:
        _JOBS[name].update(status="done", progress=100.0)


def _start_job(name: str, runner) -> None:
    job = _JOBS.get(name)
    if job and job["status"] == "running":
        raise HTTPException(status_code=409, detail=f"{name} is already running")
    _JOBS[name] = {"status": "running", "progress": None, "detail": ""}
    _TASKS[name] = asyncio.create_task(_run_job(name, runner))


@router.post("/install/{name}")
async def start_install(name: str, user: Annotated[str, Depends(get_current_user)]) -> dict:
    if name not in _RUNNERS:
        raise HTTPException(status_code=404, detail=f"Unknown installer: {name}")
    _start_job(name, _RUNNERS[name])
    return {"started": name}


@router.get("/install/status")
async def install_status(user: Annotated[str, Depends(get_current_user)]) -> dict:
    return {"jobs": _JOBS}


# --- Spotify in-app OAuth -----------------------------------------------------
# Same browser flow tools/spotify_auth.py runs, driven from the Settings tab.
# The browser opens on the machine running the backend — correct for this
# single-machine app (Phase 5 remote access is paused).


def _spotify_oauth_flow(settings: Settings) -> str:
    """Blocking: opens the browser, waits for the localhost redirect, returns
    the refresh token. Runs in a thread via asyncio.to_thread."""
    from spotipy.cache_handler import MemoryCacheHandler
    from spotipy.oauth2 import SpotifyOAuth

    from tools.spotify import _REDIRECT_URI, _SCOPE

    oauth = SpotifyOAuth(
        client_id=settings.spotify_client_id,
        client_secret=settings.spotify_client_secret,
        redirect_uri=_REDIRECT_URI,
        scope=_SCOPE,
        cache_handler=MemoryCacheHandler(),
        open_browser=True,
    )
    code = oauth.get_auth_response()
    token_info = oauth.get_access_token(code, as_dict=True, check_cache=False)
    return token_info["refresh_token"]


async def _run_spotify_oauth(job: str) -> None:
    import tools.spotify as spotify_tool

    _JOBS[job]["detail"] = "waiting for authorization in the browser"
    refresh_token = await asyncio.to_thread(_spotify_oauth_flow, get_settings())
    envfile.write_env_values({"SPOTIFY_REFRESH_TOKEN": refresh_token})
    get_settings.cache_clear()
    # Drop any access token minted from the old refresh token.
    spotify_tool._token_cache.clear()
    _JOBS[job]["detail"] = "connected"


@router.post("/spotify/connect")
async def spotify_connect(user: Annotated[str, Depends(get_current_user)]) -> dict:
    settings = get_settings()
    if not (settings.spotify_client_id and settings.spotify_client_secret):
        raise HTTPException(
            status_code=400,
            detail="Save spotify_client_id and spotify_client_secret first",
        )
    _start_job("spotify_oauth", _run_spotify_oauth)
    return {"started": "spotify_oauth"}


# --- 2FA (TOTP) enrollment ----------------------------------------------------
# Managed while logged in (all authed). The secret is only persisted on /enable
# after the user proves they can generate a valid code — so a mis-scanned QR can
# never lock them out. jarvis_password/jwt_secret handling precedent: not _FIELDS.


class TwoFAEnable(BaseModel):
    secret: str
    code: str


class TwoFADisable(BaseModel):
    code: str


@router.post("/2fa/generate")
async def twofa_generate(user: Annotated[str, Depends(get_current_user)]) -> dict:
    """Fresh secret + provisioning URI + a QR data-URI to scan. Does NOT persist —
    the user confirms with /2fa/enable."""
    settings = get_settings()
    secret = pyotp.random_base32()
    uri = pyotp.TOTP(secret).provisioning_uri(
        name=settings.jarvis_username, issuer_name="Jarvis"
    )
    img = qrcode.make(uri)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    qr_data_uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    return {"secret": secret, "uri": uri, "qr": qr_data_uri}


@router.post("/2fa/enable")
async def twofa_enable(req: TwoFAEnable, user: Annotated[str, Depends(get_current_user)]) -> dict:
    if not pyotp.TOTP(req.secret).verify(req.code):
        raise HTTPException(status_code=400, detail="Code doesn't match — try again")
    envfile.write_env_values({"TOTP_SECRET": req.secret})
    get_settings.cache_clear()
    return {"enabled": True}


@router.post("/2fa/disable")
async def twofa_disable(req: TwoFADisable, user: Annotated[str, Depends(get_current_user)]) -> dict:
    settings = get_settings()
    if not settings.totp_secret:
        raise HTTPException(status_code=400, detail="2FA is not enabled")
    if not pyotp.TOTP(settings.totp_secret).verify(req.code):
        raise HTTPException(status_code=400, detail="Code doesn't match — try again")
    envfile.write_env_values({"TOTP_SECRET": ""})
    get_settings.cache_clear()
    return {"enabled": False}


# --- Integration test endpoints (Milestone AC) ---------------------------------
# One cheap REAL call per integration, reporting pass/fail with the actual
# error — no more silent misconfig. Each tester returns a human detail string
# on success and raises on failure (a "not configured" RuntimeError included).


async def _test_llm() -> str:
    """1-token live round-trip on the configured provider/model — the brain-choice
    validation. Same litellm plumbing as agent.py, so a pass here means chat works."""
    import llm

    settings = get_settings()
    kwargs: dict = {
        "model": agent._resolve_model(settings),
        "messages": [{"role": "user", "content": "Say OK"}],
        "max_tokens": 1,
    }
    if settings.llm_provider == "ollama":
        kwargs["api_base"] = settings.ollama_base_url
        kwargs["think"] = False
    elif settings.llm_provider == "nvidia":
        kwargs["api_base"] = "https://integrate.api.nvidia.com/v1"
    await llm.acomplete(kwargs, "setup")
    return f"Live round-trip OK on {kwargs['model']}"


def _test_email_sync() -> str:
    import imaplib

    settings = get_settings()
    if not (settings.gmail_email and settings.gmail_app_password):
        raise RuntimeError("Gmail is not configured — save address and app password first")
    with imaplib.IMAP4_SSL("imap.gmail.com") as imap:
        imap.login(settings.gmail_email, settings.gmail_app_password)
    return f"IMAP login OK as {settings.gmail_email}"


async def _test_email() -> str:
    return await asyncio.to_thread(_test_email_sync)


async def _test_github() -> str:
    settings = get_settings()
    if not settings.github_token:
        raise RuntimeError("GitHub is not configured — save a token first")
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.get(
            "https://api.github.com/user",
            headers={"Authorization": f"Bearer {settings.github_token}"},
        )
        resp.raise_for_status()
        return f"Authenticated as {resp.json().get('login', '?')}"


def _test_spotify_sync() -> str:
    from spotipy.cache_handler import MemoryCacheHandler
    from spotipy.oauth2 import SpotifyOAuth

    from tools.spotify import _REDIRECT_URI, _SCOPE

    settings = get_settings()
    if not (settings.spotify_client_id and settings.spotify_client_secret
            and settings.spotify_refresh_token):
        raise RuntimeError("Spotify is not connected — save credentials and Connect first")
    oauth = SpotifyOAuth(
        client_id=settings.spotify_client_id,
        client_secret=settings.spotify_client_secret,
        redirect_uri=_REDIRECT_URI,
        scope=_SCOPE,
        cache_handler=MemoryCacheHandler(),
        open_browser=False,
    )
    oauth.refresh_access_token(settings.spotify_refresh_token)
    return "Token refresh OK — Spotify is connected"


async def _test_spotify() -> str:
    return await asyncio.to_thread(_test_spotify_sync)


async def _test_discord() -> str:
    settings = get_settings()
    if not settings.discord_bot_token:
        raise RuntimeError("Discord is not configured — save a bot token first")
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.get(
            "https://discord.com/api/v10/users/@me",
            headers={"Authorization": f"Bot {settings.discord_bot_token}"},
        )
        resp.raise_for_status()
        return f"Bot authenticated as {resp.json().get('username', '?')}"


async def _test_telegram() -> str:
    import telegram as telegram_bridge

    settings = get_settings()
    if not settings.telegram_bot_token:
        raise RuntimeError("Telegram is not configured — save a bot token first")
    data = await telegram_bridge._api(settings, "getMe", {})
    username = (data.get("result") or {}).get("username", "?")
    chat = f"paired with chat {settings.telegram_chat_id}" if settings.telegram_chat_id \
        else "no chat paired yet"
    return f"Bot @{username} OK; {chat}"


async def _test_homeassistant() -> str:
    settings = get_settings()
    if not (settings.homeassistant_url and settings.homeassistant_token):
        raise RuntimeError("Home Assistant is not configured — save URL and token first")
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.get(
            f"{settings.homeassistant_url.rstrip('/')}/api/",
            headers={"Authorization": f"Bearer {settings.homeassistant_token}"},
        )
        resp.raise_for_status()
        return "Home Assistant API reachable"


async def _test_code_sandbox() -> str:
    """Milestone AP — probe the Docker isolation primitive (an AC-style Test):
    `docker run --rm hello-world`. Only meaningful when CODE_SANDBOX=docker."""
    settings = get_settings()
    if settings.code_sandbox != "docker":
        raise RuntimeError("Code sandbox is 'off' — set it to 'docker' to use containment")

    def _probe() -> str:
        try:
            result = subprocess.run(
                ["docker", "run", "--rm", "hello-world"],
                capture_output=True, text=True, timeout=25,
            )
        except FileNotFoundError:
            raise RuntimeError("docker command not found — install Docker Desktop and start it")
        if result.returncode != 0:
            raise RuntimeError(
                (result.stderr or result.stdout or "docker run failed").strip()[:300]
            )
        return "Docker OK — sandboxed python will run network-none in python:3.12-slim"

    return await asyncio.to_thread(_probe)


_TESTERS = {
    "llm": _test_llm,
    "email": _test_email,
    "github": _test_github,
    "spotify": _test_spotify,
    "discord": _test_discord,
    "telegram": _test_telegram,
    "homeassistant": _test_homeassistant,
    "code_sandbox": _test_code_sandbox,
}


@router.post("/test/{integration}")
async def test_integration(
    integration: str, user: Annotated[str, Depends(get_current_user)]
) -> dict:
    if integration not in _TESTERS:
        raise HTTPException(status_code=404, detail=f"Unknown integration: {integration}")
    try:
        detail = await asyncio.wait_for(_TESTERS[integration](), timeout=30)
        return {"ok": True, "detail": detail}
    except asyncio.TimeoutError:
        return {"ok": False, "detail": "Timed out after 30s"}
    except Exception as e:
        # friendly_error rewrites litellm failures (the "llm" tester) into
        # actionable text and passes every other integration's error through.
        import llm

        return {"ok": False, "detail": llm.friendly_error(e) or type(e).__name__}


# --- Guided Telegram pairing (Milestone AC) -------------------------------------
# Paste bot token → backend polls getUpdates → "now message your bot" → the
# first sender's chat id auto-fills TELEGRAM_CHAT_ID. NOTE: Telegram allows one
# getUpdates consumer — if the bridge loop is already polling (token was set at
# startup), Telegram returns 409; pair before restarting, or expect that error.


async def _run_telegram_pair(job: str) -> None:
    import telegram as telegram_bridge

    settings = get_settings()
    if not settings.telegram_bot_token:
        raise RuntimeError("Save telegram_bot_token first")
    # Skip any backlog so a stale message can't pair the wrong chat.
    data = await telegram_bridge._api(settings, "getUpdates", {"offset": -1}, timeout=15)
    stale = data.get("result", [])
    offset = stale[-1]["update_id"] + 1 if stale else 0
    _JOBS[job]["detail"] = "Now send your bot any message from your phone…"
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        data = await telegram_bridge._api(
            settings, "getUpdates", {"offset": offset, "timeout": 20}, timeout=30
        )
        for update in data.get("result", []):
            offset = update["update_id"] + 1
            chat = (update.get("message") or {}).get("chat") or {}
            if chat.get("id"):
                envfile.write_env_values({"TELEGRAM_CHAT_ID": str(chat["id"])})
                get_settings.cache_clear()
                name = chat.get("first_name") or chat.get("username") or chat["id"]
                _JOBS[job]["detail"] = f"Paired with {name} (chat {chat['id']})"
                return
    raise RuntimeError("No message received within 2 minutes — start pairing again")


@router.post("/telegram/pair")
async def telegram_pair(user: Annotated[str, Depends(get_current_user)]) -> dict:
    if not get_settings().telegram_bot_token:
        raise HTTPException(status_code=400, detail="Save telegram_bot_token first")
    _start_job("telegram_pair", _run_telegram_pair)
    return {"started": "telegram_pair"}


# --- Audio device listing (Milestone AC voice check) ----------------------------


@router.get("/voice/devices")
async def voice_devices(user: Annotated[str, Depends(get_current_user)]) -> dict:
    try:
        import sounddevice as sd

        devices = await asyncio.to_thread(sd.query_devices)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Could not query audio devices: {e}")
    return {
        "devices": [
            {
                "index": i,
                "name": d["name"],
                "inputs": d["max_input_channels"],
                "outputs": d["max_output_channels"],
            }
            for i, d in enumerate(devices)
        ]
    }
