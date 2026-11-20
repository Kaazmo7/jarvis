"""Milestone AM's measure-first gate — is rolling (streaming) STT worth it on
this CPU?

Today the voice loop captures the whole utterance, then transcribes once; the
user waits out that full transcribe after they stop talking. The streaming
design re-transcribes the growing buffer every chunk, so only the *final*
window's cost lands after speech ends — but each intermediate window must
finish inside one chunk interval or the windows pile up and fight the LLM for
cores.

This benchmark synthesizes a known utterance with the local TTS (Kokoro,
Piper fallback), resamples to whisper's 16kHz, then measures:
  - full-buffer transcribe (today's post-endpoint wait)
  - rolling windows at CHUNK_SECONDS increments: per-window cost, whether
    each window fits its real-time budget, and the final window's cost
    (the streaming design's post-endpoint wait)

Run:  cd backend && python evals/stt_benchmark.py
Not a pytest — needs the real local models and is slow. Results go to stdout
and evals/results/ (gitignored), same convention as run_evals.py.
"""
import json
import sys
import time
import wave
import io
from datetime import datetime
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import voice  # noqa: E402

_RESULTS_DIR = Path(__file__).resolve().parent / "results"

PHRASE = (
    "Hey Jarvis, could you check the weather for tomorrow morning and let me "
    "know if I need an umbrella before I leave for work?"
)
CHUNK_SECONDS = 1.0


def _wav_to_16k_float(wav_bytes: bytes) -> np.ndarray:
    with wave.open(io.BytesIO(wav_bytes)) as wf:
        rate = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if rate != voice.SAMPLE_RATE:
        # Linear resample is plenty for a latency benchmark.
        target_len = int(len(samples) * voice.SAMPLE_RATE / rate)
        samples = np.interp(
            np.linspace(0, len(samples) - 1, target_len),
            np.arange(len(samples)),
            samples,
        ).astype(np.float32)
    return samples


def _transcribe(samples: np.ndarray) -> tuple[str, float]:
    start = time.monotonic()
    segments, _ = voice._whisper().transcribe(samples)
    text = " ".join(s.text.strip() for s in segments).strip()
    return text, time.monotonic() - start


def main() -> int:
    print(f"Synthesizing test utterance ({len(PHRASE)} chars)…")
    samples = _wav_to_16k_float(voice._synthesize_sync(PHRASE))
    duration = len(samples) / voice.SAMPLE_RATE
    print(f"Utterance: {duration:.1f}s of audio\n")

    _transcribe(samples[: voice.SAMPLE_RATE])  # warm the model outside timing

    text, full_time = _transcribe(samples)
    print(f"Full-buffer transcribe (today's design): {full_time:.2f}s")
    print(f"  transcript: {text!r}\n")

    chunk = int(CHUNK_SECONDS * voice.SAMPLE_RATE)
    windows = []
    print(f"Rolling windows every {CHUNK_SECONDS:.0f}s:")
    for end in range(chunk, len(samples) + chunk, chunk):
        window = samples[: min(end, len(samples))]
        _, took = _transcribe(window)
        fits = took < CHUNK_SECONDS
        windows.append({"seconds": round(len(window) / voice.SAMPLE_RATE, 1),
                        "transcribe_s": round(took, 2), "fits_budget": fits})
        print(f"  {len(window) / voice.SAMPLE_RATE:5.1f}s buffer → {took:.2f}s"
              f"  {'fits' if fits else 'OVER BUDGET'}")
        if len(window) == len(samples):
            break

    final_window = windows[-1]["transcribe_s"]
    total_rolling = sum(w["transcribe_s"] for w in windows)
    all_fit = all(w["fits_budget"] for w in windows[:-1])
    saved = full_time - final_window
    print(f"\nPost-endpoint wait: {full_time:.2f}s today vs {final_window:.2f}s streaming"
          f" (saves {saved:.2f}s)")
    print(f"Total CPU spent transcribing: {full_time:.2f}s today vs {total_rolling:.2f}s streaming"
          f" ({total_rolling / full_time:.1f}x)")
    verdict = (
        "STREAM: intermediate windows fit the real-time budget and the final "
        "window is meaningfully cheaper than the full pass."
        if all_fit and saved > 0.3
        else "PARK: rolling windows don't pay for themselves on this CPU — "
             "fold into Milestone P's re-baseline."
    )
    print(f"\nVerdict: {verdict}")

    _RESULTS_DIR.mkdir(exist_ok=True)
    out = _RESULTS_DIR / f"stt_benchmark-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps({
        "ran_at": datetime.now().isoformat(timespec="seconds"),
        "utterance_seconds": round(duration, 1),
        "full_transcribe_s": round(full_time, 2),
        "windows": windows,
        "final_window_s": final_window,
        "total_rolling_s": round(total_rolling, 2),
        "verdict": verdict,
    }, indent=2), encoding="utf-8")
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
