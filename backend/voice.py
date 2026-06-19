import asyncio
import io
import sys
import tempfile
import wave
from functools import lru_cache
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel
from kokoro_onnx import Kokoro
from openwakeword.model import Model as WakewordModel
from piper import PiperVoice

# When frozen (PyInstaller), __file__ resolves into the temp/_internal bundle
# dir instead, so fall back to this machine's fixed install path.
if getattr(sys, "frozen", False):
    _VOICE_MODELS_DIR = Path(r"C:\Users\dudle\Projects\jarvis\backend\voice_models")
else:
    _VOICE_MODELS_DIR = Path(__file__).parent / "voice_models"
_PIPER_MODEL_PATH = _VOICE_MODELS_DIR / "en_US-lessac-medium.onnx"
_KOKORO_MODEL_PATH = _VOICE_MODELS_DIR / "kokoro-v1.0.onnx"
_KOKORO_VOICES_PATH = _VOICE_MODELS_DIR / "voices-v1.0.bin"
_KOKORO_VOICE = "bm_george"
_WAKEWORD_MODEL_PATH = _VOICE_MODELS_DIR / "hey_jarvis_v0.1.onnx"
_MELSPEC_MODEL_PATH = _VOICE_MODELS_DIR / "melspectrogram.onnx"
_EMBEDDING_MODEL_PATH = _VOICE_MODELS_DIR / "embedding_model.onnx"

# Only "hey_jarvis" exists as a pretrained model — a bare "Jarvis" wake word
# would need custom training, deferred to a future phase.
WAKEWORD_NAME = "hey_jarvis_v0.1"
# Tuned against a "hey jarviss"-ish near-miss phrase scoring ~0.5 in testing,
# vs. ~0.99 for the real phrase — comfortably above the near-miss, below the hit.
WAKEWORD_THRESHOLD = 0.6
SAMPLE_RATE = 16000
FRAME_SAMPLES = 1280  # 80ms at 16kHz — openWakeWord's recommended chunk size


@lru_cache
def _whisper() -> WhisperModel:
    return WhisperModel("base", device="cpu", compute_type="int8")


@lru_cache
def _piper() -> PiperVoice:
    return PiperVoice.load(str(_PIPER_MODEL_PATH))


@lru_cache
def _kokoro() -> Kokoro:
    return Kokoro(str(_KOKORO_MODEL_PATH), str(_KOKORO_VOICES_PATH))


@lru_cache
def _wakeword() -> WakewordModel:
    return WakewordModel(
        wakeword_models=[str(_WAKEWORD_MODEL_PATH)],
        inference_framework="onnx",
        melspec_model_path=str(_MELSPEC_MODEL_PATH),
        embedding_model_path=str(_EMBEDDING_MODEL_PATH),
    )


def predict_wakeword(frame: np.ndarray) -> float:
    return _wakeword().predict(frame)[WAKEWORD_NAME]


def reset_wakeword() -> None:
    _wakeword().reset()


def _transcribe_sync(audio_bytes: bytes) -> str:
    with tempfile.NamedTemporaryFile(suffix=".webm", delete=False) as f:
        f.write(audio_bytes)
        path = f.name
    try:
        segments, _ = _whisper().transcribe(path)
        return " ".join(s.text.strip() for s in segments).strip()
    finally:
        Path(path).unlink(missing_ok=True)


def _samples_to_wav(samples: np.ndarray, sample_rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes((samples * 32767).clip(-32768, 32767).astype(np.int16).tobytes())
    return buf.getvalue()


def _synthesize_sync(text: str) -> bytes:
    if _KOKORO_MODEL_PATH.exists() and _KOKORO_VOICES_PATH.exists():
        samples, sample_rate = _kokoro().create(text, voice=_KOKORO_VOICE, speed=1.0, lang="en-us")
        return _samples_to_wav(samples, sample_rate)
    # Fallback: Piper TTS if Kokoro model files not downloaded
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        path = f.name
    try:
        with wave.open(path, "wb") as wav_file:
            _piper().synthesize_wav(text, wav_file)
        return Path(path).read_bytes()
    finally:
        Path(path).unlink(missing_ok=True)


def _transcribe_pcm_sync(pcm_bytes: bytes) -> str:
    samples = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
    segments, _ = _whisper().transcribe(samples)
    return " ".join(s.text.strip() for s in segments).strip()


async def transcribe(audio_bytes: bytes) -> str:
    return await asyncio.to_thread(_transcribe_sync, audio_bytes)


async def transcribe_pcm(pcm_bytes: bytes) -> str:
    return await asyncio.to_thread(_transcribe_pcm_sync, pcm_bytes)


async def synthesize(text: str) -> bytes:
    return await asyncio.to_thread(_synthesize_sync, text)
