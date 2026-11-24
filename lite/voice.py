"""Optional local transcription and speech. Import Whisper and Kokoro only when first used."""
import logging
import os
import subprocess
import sys
import threading
import wave
from functools import lru_cache
from io import BytesIO
from pathlib import Path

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


KOKORO_FILES = ("kokoro-v1.0.onnx", "voices-v1.0.bin")
KOKORO_VOICE = "bm_george"  # the British voice full Jarvis uses
_kokoro_lock = threading.Lock()
log = logging.getLogger(__name__)


def kokoro_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).with_name("kokoro")
    return Path(__file__).resolve().parents[1] / "desktop-lite" / ".build" / "kokoro"


def kokoro_available() -> bool:
    return all((kokoro_dir() / name).is_file() for name in KOKORO_FILES)


@lru_cache(maxsize=1)
def _kokoro():
    from kokoro_onnx import Kokoro

    folder = kokoro_dir()
    return Kokoro(str(folder / KOKORO_FILES[0]), str(folder / KOKORO_FILES[1]))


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
