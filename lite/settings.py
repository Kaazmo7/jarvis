import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

# Chosen by benchmark on 2026-11-22: all 43 graded tasks passed, fastest worst-case of the
# perfect scorers. Gemma 4 31B, the previous default, stopped answering on NVIDIA's free tier.
DEFAULT_MODEL = "nvidia/nemotron-3-ultra-550b-a55b"
ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    api_key: str = field(default="", repr=False)
    model: str = DEFAULT_MODEL
    home: Path = Path.home() / ".jarvis-lite"
    port: int = 8001
    voice_enabled: bool = False
    google_client_id: str = field(default="", repr=False)
    google_client_secret: str = field(default="", repr=False)
    brave_search_key: str = field(default="", repr=False)

    @classmethod
    def from_environment(cls) -> "Settings":
        saved = dotenv_values(ROOT / ".env", encoding="utf-8-sig")

        def value(name: str, default: str = "") -> str:
            return os.environ.get(name, saved.get(name) or default).strip()

        key = value("NVIDIA_API_KEY")
        # Full Jarvis can keep its key in the OS vault. Lite uses a directly
        # supplied NVIDIA_API_KEY when the shared file contains that reference.
        if key.startswith("keyring:"):
            key = ""
        return cls(
            api_key=key,
            model=value("JARVIS_LITE_MODEL") or DEFAULT_MODEL,
            home=Path(value("JARVIS_LITE_HOME") or cls.home).expanduser(),
            port=int(value("JARVIS_LITE_PORT") or cls.port),
            voice_enabled=value("JARVIS_LITE_VOICE").lower() in {"1", "true", "yes", "on"},
            google_client_id=value("JARVIS_LITE_GOOGLE_CLIENT_ID"),
            google_client_secret=value("JARVIS_LITE_GOOGLE_CLIENT_SECRET"),
            brave_search_key=value("JARVIS_LITE_BRAVE_SEARCH_KEY"),
        )
