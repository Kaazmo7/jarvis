import os
import sys
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Per-user data root for a frozen build when JARVIS_HOME isn't set. MUST be a
# real, writable, machine-independent location that exists for ANY user — never a
# hardcoded dev path. Matches the supervisor's ~/.jarvis convention so `.env`, the
# DB, and voice models all live in one place regardless of who installed it.
_DEFAULT_INSTALL_ROOT = Path.home() / ".jarvis"


def install_root() -> Path:
    """The data root — the folder holding `.env`, the DB, and `voice_models/`.
    Shared by config, memory, and voice so all resolve the same way. In dev it's
    the repo (relative to this file). Under PyInstaller `__file__` points into an
    ephemeral temp bundle, so we use `JARVIS_HOME` if set, else `~/.jarvis`
    (created on demand) — a per-user location that works on every machine."""
    if getattr(sys, "frozen", False):
        home = os.environ.get("JARVIS_HOME")
        root = Path(home) if home else _DEFAULT_INSTALL_ROOT
        root.mkdir(parents=True, exist_ok=True)  # first run on a fresh machine
        return root
    # Resolved relative to this file, not cwd — .env lives in the project root,
    # but uvicorn is run from backend/, so a bare ".env" never matched.
    return Path(__file__).resolve().parent.parent


_ENV_FILE = install_root() / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=_ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    @model_validator(mode="after")
    def _resolve_keyring_sentinels(self):
        # Milestone AR — a secret stored in the OS credential store leaves a
        # `keyring:<ENV_KEY>` sentinel in .env; resolve it back to the real value
        # at load time so the rest of the app never sees the sentinel. Applied
        # unconditionally (not flag-gated): a sentinel must resolve even after
        # SECRETS_IN_KEYRING is turned off, until a plaintext write replaces it.
        # Non-sentinel values (the common case) are a cheap startswith check —
        # keyring is never imported for them.
        import secrets_store

        for name, value in self.__dict__.items():
            if secrets_store.is_sentinel(value):
                object.__setattr__(self, name, secrets_store.resolve(value))
        return self

    # Auth
    jarvis_username: str = "admin"
    jarvis_password: str = "changeme"
    jwt_secret: str = "dev-secret-change-before-exposing-to-network"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    # Milestone J — optional TOTP second factor on /auth/login. Blank = 2FA off
    # (opt-in, so upgrading never locks the user out). Managed via /setup/2fa/*.
    totp_secret: str = ""

    # Milestones J+L — refuse host-mutating and surveillance/file-reading tools
    # (agent._REMOTE_BLOCKED) when a chat arrives through the public tunnel.
    # Secure default.
    remote_tool_restrictions: bool = True

    # Milestone BI — hard kill switch for the local interactive PTY surface.
    # Read at handshake, but restart-required in Settings so an already-running
    # session is also torn down by the normal app restart.
    terminal_enabled: bool = True

    # Milestone AI — once untrusted content (web page, search snippets, email
    # body) enters a turn, further URL/query egress pauses for approval
    # (refused in background tasks) to block prompt-injection exfiltration.
    # Secure default.
    taint_tool_restrictions: bool = True

    # Milestone AP — sandbox tier for run_code("python", …). "off" = host
    # subprocess (behavior byte-identical to before this milestone); "docker" =
    # a network-none, resource-capped python:3.12-slim container per invocation.
    # powershell/run_shell always stay on the host — they act on THIS machine.
    # Approval-gating is unchanged either way (containment, not a gate swap).
    code_sandbox: str = "off"

    # Milestone AF — sleep-time memory consolidation: after this many idle
    # minutes, run fact-dedupe / summary-rewrite / fact-extraction passes.
    # Off by default (the OFF-loop precedent).
    sleep_memory_enabled: bool = False
    sleep_memory_idle_minutes: int = 30

    # Milestone AG — heartbeat: a periodic agent turn over the checklist note
    # ("heartbeat checklist") that alerts only when something needs attention.
    # Off by default (the OFF-loop precedent).
    heartbeat_enabled: bool = False
    heartbeat_interval_minutes: int = 30

    # Milestone AJ — speak deliverable events (reminders, briefings, task
    # results, timer chimes) on speaker-capable devices. Decided per connection
    # at the /device handshake, so changes apply to NEW connections.
    announce_enabled: bool = False

    # Milestone AB — semantic memory: embed notes/facts/read documents with a
    # local Ollama model and recall them by meaning, not keywords. Off by default
    # (needs the embedding model pulled); enabling backfills existing notes/facts.
    semantic_memory_enabled: bool = False
    embedding_model: str = "nomic-embed-text"

    # Milestone AR — store secret-classed .env values in the OS credential store
    # (DPAPI via keyring), leaving a `keyring:<KEY>` sentinel in .env. Off by
    # default = plaintext .env exactly as today. A one-time startup migration
    # moves existing plaintext secrets over when this is first enabled.
    secrets_in_keyring: bool = False

    # Milestone AS — offer the autonomous task loop an update_plan tool (the
    # TodoWrite pattern: an explicit re-read checklist for multi-step work).
    # Measure-first — a plan adds rounds/tokens that are free on GPU but may
    # cost more wall-clock than they buy on CPU; off by default = byte-identical
    # task behavior. Read per task launch, so no restart is needed.
    task_planning_enabled: bool = False

    # Milestone AQ (step 2) — update check for the installed app. A daily backend
    # tick fetches this public manifest and notifies when it names a newer build;
    # check-and-notify only (the NSIS installer does the in-place upgrade). Dev
    # builds never check. Read per tick, so a toggle needs no restart.
    update_check_enabled: bool = True
    update_manifest_url: str = "https://m4tthew.org/jarvis/latest.json"

    # LLM
    llm_provider: str = "claude"
    anthropic_api_key: str = ""
    # Milestone AC — Claude model is a proper settings field (like OLLAMA_MODEL)
    anthropic_model: str = "claude-sonnet-4-6"
    openai_api_key: str = ""
    google_api_key: str = ""
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1:8b"
    ollama_vision_model: str = "llava"
    # Ollama's own default is 4096 — too small once the tool schemas (~1.5-3.5k
    # tokens depending on how many groups are gated in) plus a real conversation
    # are counted. Overflow silently evicts the front of the prompt (--keep is
    # tiny), which is exactly where the tool definitions live, so the model
    # loses the ability to emit real tool calls the longer a chat runs.
    ollama_num_ctx: int = 8192
    # build.nvidia.com model catalog is large and shifts often, so this stays a
    # free-text field (like ollama_model) rather than a fixed dropdown.
    nvidia_api_key: str = ""
    nvidia_model: str = "meta/llama-3.3-70b-instruct"
    # Groq's LPU inference is dramatically faster than NVIDIA's free-tier NIM
    # endpoint for tool-calling (measured ~1-2s vs ~380s) — worth having as a
    # separate cloud option, not just a fallback.
    groq_api_key: str = ""
    groq_model: str = "qwen/qwen3.6-27b"

    # App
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

    # Milestone W — Telegram bridge (two-way, long polling, outbound-only).
    # chat_id is the hard allowlist: blank = incoming messages never reach the
    # agent (the bridge replies only with a setup hint).
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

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
    silence_frames_to_stop: int = 6
    # Lower values start processing sooner after a command, at the cost of
    # being less forgiving of long pauses mid-sentence.
    voice_sentence_min_chars: int = 18
    max_command_frames: int = 100
    wakeword_model: Literal["hey_jarvis", "jarvis"] = "hey_jarvis"
    wakeword_verifier_threshold: float = 0.1

    # Milestone E — native always-on local voice
    local_voice_enabled: bool = False
    local_voice_muted: bool = False
    voice_prewarm_enabled: bool = True
    # custom_piper uses a personally-authorized ONNX voice model placed in
    # backend/voice_models/. voice.py restricts this to a filename.
    tts_voice: Literal["kokoro", "piper", "custom_piper"] = "kokoro"
    custom_piper_model: str = "jarvis-custom.onnx"
    audio_input_device: str = ""   # sounddevice index (digit) or name; "" = default
    audio_output_device: str = ""

    # Milestone K — wake-word barge-in: "hey jarvis" while Jarvis is speaking
    # stops playback and listens. Threshold sits above wakeword_threshold
    # because playback echo feeds the model during the barge-in window.
    bargein_enabled: bool = True
    bargein_threshold: float = 0.75
    # A deliberately narrow speech recognizer that accepts only "stop" or
    # "cancel" while the local speaker is actively playing a reply.
    bare_stop_enabled: bool = True

    # Milestone X — follow-up window: after a spoken reply finishes, listen
    # this many seconds for a follow-up command WITHOUT the wake word (speech
    # detected by RMS). 0 = off (default, matching the OFF-loop precedent).
    followup_window_seconds: float = 0.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
