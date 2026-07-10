import asyncio
import io
import re
import tempfile
import wave
from functools import lru_cache
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel
from kokoro_onnx import Kokoro
from openwakeword.model import Model as WakewordModel
from piper import PiperVoice

from config import install_root

# Shares config.install_root() so a frozen build (where __file__ points into the
# PyInstaller bundle, not the project) resolves voice_models the same way .env
# does — including the JARVIS_HOME override. In dev this equals
# Path(__file__).parent / "voice_models" as before.
_VOICE_MODELS_DIR = install_root() / "backend" / "voice_models"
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


# Milestone K — streaming TTS. Pure text helper: split complete sentences off
# the front of a growing token buffer so each can be synthesized/played while
# the rest of the reply is still generating. Only split where a terminator is
# followed by whitespace — a terminator at the buffer's end may be mid-number
# or mid-abbreviation with more tokens coming (the caller flushes the remainder
# when the stream ends). The minimum length keeps "Dr." / "1." / one-word
# fragments from producing choppy synth calls; short sentences merge into the
# next one.
_SENTENCE_MIN_CHARS = 25
_SENTENCE_END = re.compile(r"[.!?…][\"')\]]*\s")


def pop_sentences(buffer: str) -> tuple[list[str], str]:
    sentences: list[str] = []
    start = 0
    for match in _SENTENCE_END.finditer(buffer):
        piece = buffer[start:match.end()].strip()
        if len(piece) >= _SENTENCE_MIN_CHARS:
            sentences.append(piece)
            start = match.end()
    return sentences, buffer[start:]
