"""Phase 11 wake-word training, step 4: evaluate the trained base model.

Two checks, mirroring the reference notebook's own methodology:
  1. Recall on held-out positive clips (voices/speeds not used in training).
  2. False-accept rate per hour against a real, unrelated ~1-hour speech
     recording (the Santa Barbara Corpus test clip openWakeWord's own
     maintainer hosts for exactly this purpose).

Run: .venv\\Scripts\\python.exe wakeword_training\\04_evaluate.py
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import openwakeword  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_prep  # noqa: E402

DATA_DIR = Path(__file__).parent / "data"
VOICE_MODELS_DIR = Path(__file__).resolve().parent.parent / "voice_models"
MODEL_PATH = DATA_DIR / "jarvis.onnx"


def load_model() -> "openwakeword.Model":
    verifier_path = DATA_DIR / "jarvis_verifier.pkl"
    kwargs = {}
    if verifier_path.is_file():
        print(f"Found {verifier_path} -- evaluating WITH the personal verifier active.")
        kwargs["custom_verifier_models"] = {"jarvis": str(verifier_path)}
        kwargs["custom_verifier_threshold"] = 0.3  # matches the reference recipe's demo
    else:
        print("No verifier found yet -- evaluating the base model alone (run 05_train_verifier.py first for the real number).")
    return openwakeword.Model(
        wakeword_model_paths=[str(MODEL_PATH)],
        melspec_model_path=str(VOICE_MODELS_DIR / "melspectrogram.onnx"),
        embedding_model_path=str(VOICE_MODELS_DIR / "embedding_model.onnx"),
        inference_framework="onnx",
        vad_threshold=0.0,  # no VAD gate for this raw evaluation
        **kwargs,
    )


def evaluate_recall(oww: "openwakeword.Model", threshold: float = 0.5) -> None:
    positive_paths = [p for p, _ in data_prep.list_wav_paths([str(DATA_DIR / "positive_clips")], 0.1, 3.0)]
    hits = 0
    scores = []
    for path in positive_paths:
        clip = data_prep.read_wav_mono16k(path)
        pcm16 = (clip * 32767).astype(np.int16)
        oww.reset()
        max_score = 0.0
        step = 1280
        for i in range(0, len(pcm16) - step, step):
            preds = oww.predict(pcm16[i : i + step])
            max_score = max(max_score, preds["jarvis"])
        scores.append(max_score)
        if max_score >= threshold:
            hits += 1
    print(f"Recall on {len(positive_paths)} training-set positive clips: {hits}/{len(positive_paths)} "
          f"({100 * hits / len(positive_paths):.1f}%) at threshold {threshold}")
    print(f"  score distribution: min={min(scores):.3f} median={sorted(scores)[len(scores)//2]:.3f} max={max(scores):.3f}")


def evaluate_false_accepts(oww: "openwakeword.Model", threshold: float = 0.5) -> None:
    import scipy.io.wavfile

    sr, data = scipy.io.wavfile.read(DATA_DIR / "santa_barbara_corpus_test_clip.wav")
    assert sr == 16000, f"expected 16kHz, got {sr}"
    duration_hours = len(data) / sr / 3600
    oww.reset()
    step = 1280
    scores = []
    for i in range(0, len(data) - step, step):
        preds = oww.predict(data[i : i + step])
        scores.append(preds["jarvis"])
    scores = np.array(scores)
    # Count distinct false-accept events (a run of consecutive above-threshold
    # frames counts once), not raw frame counts.
    above = scores >= threshold
    events = np.sum(above & ~np.roll(above, 1))
    print(f"False-accept rate on {duration_hours:.2f}h of unrelated real speech "
          f"(Santa Barbara Corpus): {events} events ({events / duration_hours:.1f}/hour) at threshold {threshold}")
    print(f"  score distribution: max={scores.max():.3f}, p99={np.percentile(scores, 99):.3f}")


def main() -> None:
    oww = load_model()
    evaluate_recall(oww)
    evaluate_false_accepts(oww)


if __name__ == "__main__":
    sys.exit(main())
