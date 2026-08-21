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

from config import get_settings, install_root
import performance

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
_JARVIS_WAKEWORD_MODEL_PATH = _VOICE_MODELS_DIR / "jarvis.onnx"
_JARVIS_VERIFIER_PATH = _VOICE_MODELS_DIR / "jarvis_verifier.pkl"
_MELSPEC_MODEL_PATH = _VOICE_MODELS_DIR / "melspectrogram.onnx"
_EMBEDDING_MODEL_PATH = _VOICE_MODELS_DIR / "embedding_model.onnx"

# Only "hey_jarvis" exists as a pretrained model — a bare "Jarvis" wake word
# would need custom training, deferred to a future phase.
WAKEWORD_NAME = "hey_jarvis_v0.1"
SAMPLE_RATE = 16000
FRAME_SAMPLES = 1280  # 80ms at 16kHz — openWakeWord's recommended chunk size
_WARMUP_STATUS = {"state": "idle", "detail": "Voice models have not been warmed."}


@lru_cache
def _whisper() -> WhisperModel:
    return WhisperModel("base", device="cpu", compute_type="int8")


@lru_cache
def _piper() -> PiperVoice:
    return PiperVoice.load(str(_PIPER_MODEL_PATH))


def custom_piper_model_path() -> Path:
    """Return the approved local custom-voice path.

    Settings accepts a filename instead of an arbitrary path so the selection
    cannot turn into a filesystem-read primitive.
    """
    name = Path(get_settings().custom_piper_model.strip()).name
    if not name.endswith(".onnx"):
        raise RuntimeError("Custom Piper model must be an .onnx filename")
    return _VOICE_MODELS_DIR / name


@lru_cache
def _custom_piper(model_path: str) -> PiperVoice:
    return PiperVoice.load(model_path)


@lru_cache
def _kokoro() -> Kokoro:
    return Kokoro(str(_KOKORO_MODEL_PATH), str(_KOKORO_VOICES_PATH))


def wakeword_ready() -> bool:
    """The one-word detector is only safe with its personal verifier."""
    settings = get_settings()
    selected = _JARVIS_WAKEWORD_MODEL_PATH if settings.wakeword_model == "jarvis" else _WAKEWORD_MODEL_PATH
    verifier_ok = settings.wakeword_model != "jarvis" or _JARVIS_VERIFIER_PATH.exists()
    return selected.exists() and verifier_ok and _MELSPEC_MODEL_PATH.exists() and _EMBEDDING_MODEL_PATH.exists()


def _wakeword_spec() -> tuple[Path, str, Path | None]:
    if get_settings().wakeword_model == "jarvis":
        return _JARVIS_WAKEWORD_MODEL_PATH, "jarvis", _JARVIS_VERIFIER_PATH
    return _WAKEWORD_MODEL_PATH, WAKEWORD_NAME, None


@lru_cache(maxsize=2)
def _wakeword(model_path: str, model_name: str, verifier_path: str = "") -> WakewordModel:
    kwargs = {}
    if verifier_path:
        kwargs = {
            "custom_verifier_models": {model_name: verifier_path},
            "custom_verifier_threshold": get_settings().wakeword_verifier_threshold,
        }
    return WakewordModel(
        wakeword_models=[model_path],
        inference_framework="onnx",
        melspec_model_path=str(_MELSPEC_MODEL_PATH),
        embedding_model_path=str(_EMBEDDING_MODEL_PATH),
        **kwargs,
    )


def predict_wakeword(frame: np.ndarray) -> float:
    path, name, verifier = _wakeword_spec()
    return _wakeword(str(path), name, str(verifier) if verifier else "").predict(frame)[name]


def reset_wakeword() -> None:
    path, name, verifier = _wakeword_spec()
    _wakeword(str(path), name, str(verifier) if verifier else "").reset()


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
    settings = get_settings()
    if settings.tts_voice == "custom_piper":
        model_path = custom_piper_model_path()
        if not model_path.exists():
            raise RuntimeError(
                f"Custom Piper voice is selected but {model_path.name} is not installed. "
                "See backend/custom_voice/README.md."
            )
        return _synthesize_piper(_custom_piper(str(model_path)), text)
    if settings.tts_voice == "kokoro" and _KOKORO_MODEL_PATH.exists() and _KOKORO_VOICES_PATH.exists():
        samples, sample_rate = _kokoro().create(text, voice=_KOKORO_VOICE, speed=1.0, lang="en-us")
        return _samples_to_wav(samples, sample_rate)
    # Piper is selected explicitly or falls back when Kokoro is unavailable.
    return _synthesize_piper(_piper(), text)


def _synthesize_piper(model: PiperVoice, text: str) -> bytes:
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        path = f.name
    try:
        with wave.open(path, "wb") as wav_file:
            model.synthesize_wav(text, wav_file)
        return Path(path).read_bytes()
    finally:
        Path(path).unlink(missing_ok=True)


def _transcribe_pcm_sync(pcm_bytes: bytes) -> str:
    samples = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
    segments, _ = _whisper().transcribe(samples)
    return " ".join(s.text.strip() for s in segments).strip()


async def transcribe(audio_bytes: bytes) -> str:
    start = performance.started()
    try:
        return await asyncio.to_thread(_transcribe_sync, audio_bytes)
    finally:
        performance.record("stt", start)


async def transcribe_pcm(pcm_bytes: bytes) -> str:
    start = performance.started()
    try:
        return await asyncio.to_thread(_transcribe_pcm_sync, pcm_bytes)
    finally:
        performance.record("stt", start)


_STOP_COMMANDS = frozenset({"stop", "cancel", "stop jarvis", "cancel jarvis"})


def is_stop_command_text(text: str) -> bool:
    """Accept only an unambiguous, standalone playback-cancel phrase.

    This intentionally does not use substring matching: a reply mentioning
    "stop" must not interrupt itself through speaker echo, and normal speech
    remains protected by the wake word.
    """
    normalized = " ".join(re.findall(r"[a-z]+", text.lower()))
    return normalized in _STOP_COMMANDS


async def is_stop_command(pcm_bytes: bytes) -> bool:
    """Recognize a bare cancel phrase from a short, playback-only mic sample."""
    return is_stop_command_text(await transcribe_pcm(pcm_bytes))


async def synthesize(text: str) -> bytes:
    start = performance.started()
    try:
        return await asyncio.to_thread(_synthesize_sync, text)
    finally:
        performance.record("tts", start)


def warmup_status() -> dict[str, str]:
    return dict(_WARMUP_STATUS)


async def prewarm() -> None:
    """Load STT/TTS off the startup path so the first spoken turn is quicker."""
    _WARMUP_STATUS.update(state="warming", detail="Loading speech models in the background.")
    try:
        await asyncio.to_thread(_whisper)
        # Run a tiny synthesis to initialize the selected engine's first-infer
        # path too. Missing optional voice models are reported, not fatal.
        await asyncio.to_thread(_synthesize_sync, "Ready.")
        _WARMUP_STATUS.update(state="ready", detail="Speech recognition and voice are ready.")
    except Exception as exc:
        _WARMUP_STATUS.update(state="degraded", detail=f"Voice warm-up skipped: {exc}")


# Milestone K — streaming TTS. Pure text helper: split complete sentences off
# the front of a growing token buffer so each can be synthesized/played while
# the rest of the reply is still generating. Only split where a terminator is
# followed by whitespace — a terminator at the buffer's end may be mid-number
# or mid-abbreviation with more tokens coming (the caller flushes the remainder
# when the stream ends). The minimum length keeps "Dr." / "1." / one-word
# fragments from producing choppy synth calls; short sentences merge into the
# next one.
_DEFAULT_SENTENCE_MIN_CHARS = 18
_SENTENCE_END = re.compile(r"[.!?…][\"')\]]*\s")


def pop_sentences(buffer: str, min_chars: int | None = None) -> tuple[list[str], str]:
    if min_chars is None:
        min_chars = max(1, get_settings().voice_sentence_min_chars)
    sentences: list[str] = []
    start = 0
    for match in _SENTENCE_END.finditer(buffer):
        piece = buffer[start:match.end()].strip()
        if len(piece) >= min_chars:
            sentences.append(piece)
            start = match.end()
    return sentences, buffer[start:]
