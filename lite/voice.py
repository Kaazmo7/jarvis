"""Optional local transcription. Import Whisper only on the first recording."""
from functools import lru_cache
from io import BytesIO


@lru_cache(maxsize=1)
def _model():
    from faster_whisper import WhisperModel

    return WhisperModel("base", device="cpu", compute_type="int8")


def transcribe(audio: bytes) -> str:
    segments, _ = _model().transcribe(BytesIO(audio), beam_size=1, vad_filter=True)
    return " ".join(segment.text.strip() for segment in segments).strip()
