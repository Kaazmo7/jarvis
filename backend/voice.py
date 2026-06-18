import asyncio
import sys
import tempfile
import wave
from functools import lru_cache
from pathlib import Path

from faster_whisper import WhisperModel
from piper import PiperVoice

# When frozen (PyInstaller), __file__ resolves into the temp/_internal bundle
# dir instead, so fall back to this machine's fixed install path.
if getattr(sys, "frozen", False):
    _VOICE_MODELS_DIR = Path(r"C:\Users\dudle\Projects\jarvis\backend\voice_models")
else:
    _VOICE_MODELS_DIR = Path(__file__).parent / "voice_models"
_PIPER_MODEL_PATH = _VOICE_MODELS_DIR / "en_US-lessac-medium.onnx"


@lru_cache
def _whisper() -> WhisperModel:
    return WhisperModel("base", device="cpu", compute_type="int8")


@lru_cache
def _piper() -> PiperVoice:
    return PiperVoice.load(str(_PIPER_MODEL_PATH))


def _transcribe_sync(audio_bytes: bytes) -> str:
    with tempfile.NamedTemporaryFile(suffix=".webm", delete=False) as f:
        f.write(audio_bytes)
        path = f.name
    try:
        segments, _ = _whisper().transcribe(path)
        return " ".join(s.text.strip() for s in segments).strip()
    finally:
        Path(path).unlink(missing_ok=True)


def _synthesize_sync(text: str) -> bytes:
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        path = f.name
    try:
        with wave.open(path, "wb") as wav_file:
            _piper().synthesize_wav(text, wav_file)
        return Path(path).read_bytes()
    finally:
        Path(path).unlink(missing_ok=True)


async def transcribe(audio_bytes: bytes) -> str:
    return await asyncio.to_thread(_transcribe_sync, audio_bytes)


async def synthesize(text: str) -> bytes:
    return await asyncio.to_thread(_synthesize_sync, text)
