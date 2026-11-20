"""Phase 11 wake-word training, step 2: synthesize positive "Jarvis" clips
locally via Kokoro TTS. Diversity comes from Kokoro's 28 English (American +
British) voices x 3 speeds -- smaller than the reference notebook's ~3400
samples (which used a multi-speaker interpolation TTS specifically built for
this), but this is deliberately the "modest base model" half of the two-stage
approach; the personal verifier model (step 5, needs the real user's voice)
is what actually drives the false-accept rate down."""
import sys
from pathlib import Path

import numpy as np
import scipy.io.wavfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import voice  # noqa: E402

OUT_DIR = Path(__file__).parent / "data" / "positive_clips"

_ENGLISH_PREFIXES = ("af_", "am_", "bf_", "bm_")
SPEEDS = (0.85, 1.0, 1.15)
PHRASE = "Jarvis"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    kokoro = voice._kokoro()
    voices = [v for v in kokoro.get_voices() if v.startswith(_ENGLISH_PREFIXES)]
    print(f"Using {len(voices)} English voices x {len(SPEEDS)} speeds = {len(voices) * len(SPEEDS)} clips")

    count = 0
    for v in voices:
        for speed in SPEEDS:
            samples, sample_rate = kokoro.create(PHRASE, voice=v, speed=speed, lang="en-us")
            samples = np.asarray(samples)
            if sample_rate != 16000:
                # openwakeword's whole pipeline (melspec/embedding models) is fixed at
                # 16kHz; Kokoro outputs 24kHz.
                idx = np.linspace(0, len(samples) - 1, num=int(len(samples) * 16000 / sample_rate))
                samples = np.interp(idx, np.arange(len(samples)), samples)
            pcm16 = (samples * 32767).astype(np.int16)
            out_path = OUT_DIR / f"{v}_{speed}.wav"
            scipy.io.wavfile.write(out_path, 16000, pcm16)
            count += 1
    print(f"Wrote {count} positive clips to {OUT_DIR}")


if __name__ == "__main__":
    sys.exit(main())
