"""Phase 11 wake-word training, step 5: train the personal verifier model.

This is the step that actually needs YOU, not synthetic data: openWakeWord's
own reference recipe (notebooks/training_models.ipynb) shows this taking the
false-accept rate from "unusable" to "<1/hour" -- the base model (step 3)
alone was never expected to be production-quality on its own.

Before running this:
  1. Record 5-10 short clips of yourself saying "Jarvis" naturally (the way
     you actually would to wake it), one word per file, as 16kHz mono WAV.
     Save them into wakeword_training/data/my_voice/positive/.
  2. Record 5-10 short clips of yourself saying OTHER things -- a sentence or
     two of ordinary speech, nothing related to the wake word. Save them into
     wakeword_training/data/my_voice/negative/.
  3. Any recorder works (Voice Recorder app, the Settings > Voice mic test,
     even a phone) as long as you convert/save as 16kHz mono WAV -- ask if
     you want a tiny helper script for that conversion step.

Run: .venv\\Scripts\\python.exe wakeword_training\\05_train_verifier.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import openwakeword  # noqa: E402

DATA_DIR = Path(__file__).parent / "data"
MY_VOICE_DIR = DATA_DIR / "my_voice"
MODEL_PATH = DATA_DIR / "jarvis.onnx"
OUTPUT_PATH = DATA_DIR / "jarvis_verifier.pkl"


def main() -> None:
    positive_dir = MY_VOICE_DIR / "positive"
    negative_dir = MY_VOICE_DIR / "negative"
    positive_clips = sorted(str(p) for p in positive_dir.glob("*.wav")) if positive_dir.is_dir() else []
    negative_clips = sorted(str(p) for p in negative_dir.glob("*.wav")) if negative_dir.is_dir() else []

    if len(positive_clips) < 3 or len(negative_clips) < 3:
        print(
            f"Need at least 3 clips each in {positive_dir} and {negative_dir} "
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
