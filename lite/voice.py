"""Optional local transcription and speech. Import Whisper and Kokoro only when first used."""
import hashlib
import logging
import os
import subprocess
import sys
import threading
import wave
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import httpx

_WINDOWS_SPEECH = """
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$reader = [IO.StreamReader]::new([Console]::OpenStandardInput(), [Text.Encoding]::UTF8)
$wave = [IO.MemoryStream]::new()
$speaker = [System.Speech.Synthesis.SpeechSynthesizer]::new()
try {
    $speaker.SetOutputToWaveStream($wave)
    $speaker.Speak($reader.ReadToEnd())
    $speaker.SetOutputToNull()
    $wave.WriteTo([Console]::OpenStandardOutput())
} finally {
    $speaker.Dispose()
    $wave.Dispose()
    $reader.Dispose()
}
"""


@lru_cache(maxsize=1)
def _model():
    from faster_whisper import WhisperModel

    bundled = Path(sys.executable).with_name("whisper-base")
    if getattr(sys, "frozen", False) and not bundled.is_dir():
        raise RuntimeError("The bundled Whisper model is missing.")
    model = str(bundled) if getattr(sys, "frozen", False) else "base"
    return WhisperModel(model, device="cpu", compute_type="int8")


def transcribe(audio: bytes) -> str:
    segments, _ = _model().transcribe(BytesIO(audio), beam_size=1, vad_filter=True)
    return " ".join(segment.text.strip() for segment in segments).strip()


KOKORO_VOICE = "bm_george"  # the British voice full Jarvis uses
# The same release full Jarvis downloads from (backend/setup_api.py). GitHub publishes no
# checksums for it, so these were recorded on first download. The full-size model is used on
# purpose: on a 12-thread laptop CPU int8 ran at 0.4x real time versus 1.6x for this one.
KOKORO_RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
KOKORO_SHA256 = {
    "kokoro-v1.0.onnx": "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5",
    "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}
KOKORO_SIZES = {"kokoro-v1.0.onnx": 325_532_387, "voices-v1.0.bin": 28_214_398}
_kokoro_lock = threading.Lock()
log = logging.getLogger(__name__)


class KokoroPack:
    """The Kokoro voice files, downloaded on first use into Jarvis Lite's data folder.

    Until they are ready, replies are read with the Windows voice.
    """

    def __init__(self, folder: Path, fetch=None):
        self.folder = folder
        self.fetch = fetch or _fetch
        self.state = "ready" if self.ready() else "missing"
        self.done = 0
        self.error = ""
        self._lock = threading.Lock()

    def ready(self) -> bool:
        return all((self.folder / name).is_file() and (self.folder / name).stat().st_size == size
                   for name, size in KOKORO_SIZES.items())

    def status(self) -> dict:
        return {"state": self.state, "done": self.done, "total": sum(KOKORO_SIZES.values()), "error": self.error}

    def ensure(self) -> None:
        """Start downloading in the background unless the voice is ready or already downloading."""
        with self._lock:
            if self.state in ("ready", "downloading"):
                return
            self.state, self.done, self.error = "downloading", 0, ""
        threading.Thread(target=self._download, name="jarvis-lite-voice", daemon=True).start()

    def _download(self) -> None:
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            for name, expected in KOKORO_SHA256.items():
                target = self.folder / name
                if target.is_file() and target.stat().st_size == KOKORO_SIZES[name]:
                    self.done += KOKORO_SIZES[name]
                    continue
                partial = target.with_name(name + ".part")
                sha = hashlib.sha256()
                # From source, full Jarvis's copy is reused; it still has to match the checksum.
                local = Path(__file__).resolve().parents[1] / "backend" / "voice_models" / name
                chunks = (_read(local) if not getattr(sys, "frozen", False) and local.is_file()
                          else self.fetch(KOKORO_RELEASE + name))
                with partial.open("wb") as file:
                    for chunk in chunks:
                        file.write(chunk)
                        sha.update(chunk)
                        self.done += len(chunk)
                if sha.hexdigest() != expected:
                    partial.unlink(missing_ok=True)
                    raise RuntimeError(f"{name} did not match its expected checksum.")
                partial.replace(target)
            self.state = "ready"
            warm_speech()
        except Exception as error:
            log.warning("Could not download the natural voice.", exc_info=True)
            self.state = "failed"
            self.error = "Check your internet connection, then try again." if isinstance(
                error, (OSError, httpx.HTTPError)) else str(error)


def _read(path: Path):
    with path.open("rb") as file:
        yield from iter(lambda: file.read(1 << 20), b"")


def _fetch(url: str):
    with httpx.stream("GET", url, follow_redirects=True, timeout=httpx.Timeout(60, connect=15)) as response:
        response.raise_for_status()
        yield from response.iter_bytes(1 << 20)


pack: KokoroPack | None = None


def use_pack(new: KokoroPack) -> None:
    global pack
    pack = new
    _kokoro.cache_clear()


def kokoro_available() -> bool:
    return pack is not None and pack.state == "ready"


@lru_cache(maxsize=1)
def _kokoro():
    from kokoro_onnx import Kokoro

    return Kokoro(str(pack.folder / "kokoro-v1.0.onnx"), str(pack.folder / "voices-v1.0.bin"))


def warm_speech() -> None:
    """Load Kokoro ahead of the first reply so it doesn't add seconds to it."""
    if kokoro_available():
        try:
            _kokoro_speech("Ready.")
        except Exception:
            log.warning("The Kokoro voice could not load; replies will use the Windows voice.", exc_info=True)


def _kokoro_speech(text: str) -> bytes:
    import numpy as np

    # Phonemization through espeak-ng is not thread-safe; replies are spoken in order anyway.
    with _kokoro_lock:
        samples, rate = _kokoro().create(text, voice=KOKORO_VOICE, speed=1.0, lang="en-us")
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
    out = BytesIO()
    with wave.open(out, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(pcm)
    return out.getvalue()


def speak(text: str) -> bytes:
    if kokoro_available():
        try:
            return _kokoro_speech(text)
        except Exception:
            log.warning("Kokoro could not speak this reply; using the Windows voice.", exc_info=True)
    return _windows_speech(text)


def _windows_speech(text: str) -> bytes:
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run(
        [str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _WINDOWS_SPEECH],
        input=text.encode("utf-8"), capture_output=True, timeout=25,
        creationflags=subprocess.CREATE_NO_WINDOW, check=True,
    )
    if not result.stdout.startswith(b"RIFF"):
        raise RuntimeError("Windows did not return wave audio.")
    return result.stdout
