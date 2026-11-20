"""Phase 11 wake-word training, step 5: train the personal verifier model.

This is the step that actually needs YOU, not synthetic data: openWakeWord's
own reference recipe (notebooks/training_models.ipynb) shows this taking the
false-accept rate from "unusable" to "<1/hour" -- the base model (step 3)
alone was never expected to be production-quality on its own (measured 89.3%
recall / 41.4 false-accepts per hour, matching the reference recipe's own
reported result for a base model at this stage).

Before running this, record two sets of clips in WHATEVER format is easiest
(m4a, mp3, wav -- this script converts automatically, no ffmpeg install or
manual conversion needed):
  1. 5-10 short clips of yourself saying "Jarvis" naturally (the way you
     actually would to wake it), one word per file.
     Save them into wakeword_training/data/my_voice/positive/.
  2. 5-10 short clips of yourself saying OTHER things -- a sentence or two of
     ordinary speech, nothing related to the wake word.
     Save them into wakeword_training/data/my_voice/negative/.
  3. Any recorder works (Windows' built-in Voice Recorder app, a phone voice
     memo, etc.) -- just drop the files in, any common audio format is fine.

Run: .venv\\Scripts\\python.exe wakeword_training\\05_train_verifier.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import openwakeword  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_prep  # noqa: E402

DATA_DIR = Path(__file__).parent / "data"
MY_VOICE_DIR = DATA_DIR / "my_voice"
CONVERTED_DIR = MY_VOICE_DIR / "_converted"
MODEL_PATH = DATA_DIR / "jarvis.onnx"
OUTPUT_PATH = DATA_DIR / "jarvis_verifier.pkl"

_AUDIO_EXTENSIONS = {".wav", ".m4a", ".mp3", ".ogg", ".flac", ".aac", ".webm"}


def _convert_dir(src_dir: Path, label: str) -> list[str]:
    if not src_dir.is_dir():
        return []
    out_dir = CONVERTED_DIR / label
    out_dir.mkdir(parents=True, exist_ok=True)
    converted = []
    for src in sorted(src_dir.iterdir()):
        if src.suffix.lower() not in _AUDIO_EXTENSIONS:
            continue
        dst = out_dir / f"{src.stem}.wav"
        data_prep.convert_to_wav16k(str(src), str(dst))
        converted.append(str(dst))
    return converted


def main() -> None:
    positive_clips = _convert_dir(MY_VOICE_DIR / "positive", "positive")
    negative_clips = _convert_dir(MY_VOICE_DIR / "negative", "negative")

    if len(positive_clips) < 3 or len(negative_clips) < 3:
        print(
            f"Need at least 3 clips each in {MY_VOICE_DIR / 'positive'} and {MY_VOICE_DIR / 'negative'} "
            f"(found {len(positive_clips)} positive, {len(negative_clips)} negative). "
            "See this script's docstring for how to record them."
        )
        return

    print(f"Training verifier on {len(positive_clips)} positive + {len(negative_clips)} negative clips of your voice...")
    openwakeword.train_custom_verifier(
        positive_reference_clips=positive_clips,
        negative_reference_clips=negative_clips,
        output_path=str(OUTPUT_PATH),
        model_name=str(MODEL_PATH),
    )
    print(f"Wrote {OUTPUT_PATH}")


if __name__ == "__main__":
    sys.exit(main())
