import sys
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolved relative to this file, not cwd — .env lives in the project root,
# but uvicorn is run from backend/, so a bare ".env" never matched.
# When frozen (PyInstaller), __file__ resolves into the temp/_internal bundle
# dir instead, so fall back to this machine's fixed install path.
if getattr(sys, "frozen", False):
    _ENV_FILE = Path(r"C:\Users\dudle\Projects\jarvis\.env")
else:
    _ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=_ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    # Auth
    jarvis_username: str = "admin"
    jarvis_password: str = "changeme"
    jwt_secret: str = "dev-secret-change-before-exposing-to-network"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    # Milestone J — optional TOTP second factor on /auth/login. Blank = 2FA off
    # (opt-in, so upgrading never locks the user out). Managed via /setup/2fa/*.
    totp_secret: str = ""

    # Milestone J — refuse host-mutating tools (run_code/run_shell/write_file/
    # open_app) when a chat arrives through the public tunnel. Secure default.
    remote_tool_restrictions: bool = True

    # LLM
    llm_provider: str = "claude"
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    google_api_key: str = ""
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1:8b"
    ollama_vision_model: str = "llava"

    # App
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    debug: bool = False
    cors_origins: list[str] = ["http://localhost:3000"]

    # Memory
    db_path: str = "jarvis.db"

    # Milestone I — scheduled DB backup (ON by default — insurance)
    backup_enabled: bool = True
    backup_dir: str = ""   # "" = backend/backups/; set to a synced folder for offsite

    # Email (Phase 2)
    gmail_email: str = ""
    gmail_app_password: str = ""

    # Calendar (Phase 15)
    calendar_password: str = ""
    calendar_port: int = 5232  # Radicale's conventional default

    # Phase 23 — Local file search
    file_search_root: str = str(Path.home())

    # Phase 30 — Weather
    default_location: str = ""

    # Phase 31 — Spotify
    spotify_client_id: str = ""
    spotify_client_secret: str = ""
    spotify_refresh_token: str = ""

    # Phase 32 — GitHub
    github_token: str = ""
    github_default_repo: str = ""

    # Phase 38 — Discord (send-only)
    discord_bot_token: str = ""
    discord_default_channel_id: str = ""

    # Milestone H — Home Assistant smart-home control
    homeassistant_url: str = ""
    homeassistant_token: str = ""

    # Phase 39 — Image generation
    image_gen_model: str = "stabilityai/sd-turbo"

    # Phase 40 — Autonomous tasks. Default sized for local CPU inference: one
    # qwen3:8b round with all tool schemas attached measured ~220s.
    task_timeout_seconds: int = 900

    # Phase 34 — Scheduled briefings
    briefing_enabled: bool = False
    briefing_time: str = "08:00"  # 24h local time, zero-padded HH:MM

    # Voice wake word tuning (Phase 10) — CLAUDE.md flags these as needing real-world adjustment
    wakeword_threshold: float = 0.6
    silence_rms_threshold: int = 500
    silence_frames_to_stop: int = 15
    max_command_frames: int = 100

    # Milestone E — native always-on local voice
    local_voice_enabled: bool = False
    audio_input_device: str = ""   # sounddevice index (digit) or name; "" = default
    audio_output_device: str = ""

    # Milestone K — wake-word barge-in: "hey jarvis" while Jarvis is speaking
    # stops playback and listens. Threshold sits above wakeword_threshold
    # because playback echo feeds the model during the barge-in window.
    bargein_enabled: bool = True
    bargein_threshold: float = 0.75


@lru_cache
def get_settings() -> Settings:
    return Settings()
