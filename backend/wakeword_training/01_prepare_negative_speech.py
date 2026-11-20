"""Phase 11 wake-word training, step 1: convert LibriSpeech dev-clean .flac
clips to 16kHz mono 16-bit PCM .wav, matching the format openwakeword.data's
filter_audio_paths/embed_clips pipeline expects. Only a subset is needed --
the reference notebook used ~5000 short Common Voice clips for this role."""
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
import scipy.io.wavfile

DATA_DIR = Path(__file__).parent / "data"
SRC_DIR = DATA_DIR / "LibriSpeech" / "dev-clean"
OUT_DIR = DATA_DIR / "librispeech_clips"
LIMIT = 3000  # matches the scale of the reference notebook's negative-speech set


def main() -> None:
    OUT_DIR.mkdir(exist_ok=True)
    flac_files = sorted(SRC_DIR.rglob("*.flac"))[:LIMIT]
    print(f"Converting {len(flac_files)} clips...")
    for i, path in enumerate(flac_files):
        data, sr = sf.read(path, dtype="float32")
        if sr != 16000:
            # LibriSpeech is already 16kHz; guard in case a different subset is used later.
            idx = np.linspace(0, len(data) - 1, num=int(len(data) * 16000 / sr))
            data = np.interp(idx, np.arange(len(data)), data)
        pcm16 = (data * 32767).astype(np.int16)
        scipy.io.wavfile.write(OUT_DIR / f"{path.stem}.wav", 16000, pcm16)
        if (i + 1) % 500 == 0:
            print(f"  {i + 1}/{len(flac_files)}")
    print(f"Done. Wrote {len(flac_files)} wav files to {OUT_DIR}")


if __name__ == "__main__":
    sys.exit(main())
