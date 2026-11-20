"""Milestone AM — measure-first check for streaming/rolling STT.

Compares two strategies for turning a captured command utterance into text:
  - baseline: today's behavior (device.py/local_voice.py) — capture the whole
    utterance, then call faster-whisper once.
  - rolling: a naive streaming implementation — re-transcribe the growing
    buffer every ROLLING_STEP_SECONDS of new audio, so a transcript is ready
    ~when the user stops talking instead of only after.

faster-whisper has no incremental decoder, so "rolling" here means repeated
full re-transcription of a growing prefix — the worst-case, simplest version
of the idea, and exactly the CPU-cost risk VISION.md's Milestone AM flags
("overlapped windows may fight the LLM for cores"). If even this shows an
acceptable overhead, a smarter implementation (e.g. only re-transcribing the
tail, VAD-gated windows) would do better; if this is already too expensive,
smarter implementations won't fix an per-inference-call cost problem.

Run: cd backend && .venv\\Scripts\\python.exe evals\\run_stt_streaming_eval.py
"""

import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import voice  # noqa: E402

ROLLING_STEP_SECONDS = 1.0
TEST_PHRASES = [
    "What's the weather going to be like this afternoon?",
    "Remind me to call the dentist tomorrow morning at nine.",
    "Can you check my inbox for anything from the school and read it back to me?",
]


def _wav_to_pcm16_16k(wav_bytes: bytes) -> bytes:
    import io
    import wave

    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        rate = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
    if rate != 16000:
        duration = len(samples) / rate
        target_len = int(duration * 16000)
        src_idx = np.linspace(0, len(samples) - 1, num=target_len)
        samples = np.interp(src_idx, np.arange(len(samples)), samples)
    return samples.astype(np.int16).tobytes()


def _transcribe_prefix_seconds(pcm16: bytes, seconds: float) -> tuple[str, float]:
    n_samples = int(seconds * 16000)
    prefix = pcm16[: n_samples * 2]  # int16 = 2 bytes/sample
    samples = np.frombuffer(prefix, dtype=np.int16).astype(np.float32) / 32768.0
    start = time.perf_counter()
    segments, _ = voice._whisper().transcribe(samples)
    text = " ".join(s.text.strip() for s in segments).strip()
    return text, time.perf_counter() - start


def main() -> None:
    print("Warming up faster-whisper (base, cpu, int8)...")
    voice._whisper()  # trigger lazy load once, outside timing

    baseline_total = 0.0
    rolling_total = 0.0
    results = []

    for phrase in TEST_PHRASES:
        wav = voice._synthesize_sync(phrase)
        pcm16 = _wav_to_pcm16_16k(wav)
        duration = len(pcm16) / 2 / 16000

        baseline_text, baseline_time = _transcribe_prefix_seconds(pcm16, duration)
        baseline_total += baseline_time

        rolling_time = 0.0
        rolling_text = ""
        step = ROLLING_STEP_SECONDS
        while step < duration:
            rolling_text, t = _transcribe_prefix_seconds(pcm16, step)
            rolling_time += t
            step += ROLLING_STEP_SECONDS
        # final window covers the full utterance, same as baseline's call
        rolling_text, t = _transcribe_prefix_seconds(pcm16, duration)
        rolling_time += t
        rolling_total += rolling_time

        results.append((phrase, duration, baseline_text, baseline_time, rolling_text, rolling_time))
        print(f"\nPhrase ({duration:.1f}s audio): {phrase!r}")
        print(f"  baseline: {baseline_time:.2f}s -> {baseline_text!r}")
        print(f"  rolling:  {rolling_time:.2f}s ({rolling_time / baseline_time:.1f}x baseline) -> {rolling_text!r}")

    print("\n=== Summary ===")
    print(f"Total baseline transcription time: {baseline_total:.2f}s")
    print(f"Total rolling transcription time:  {rolling_total:.2f}s")
    print(f"Overhead multiplier: {rolling_total / baseline_total:.2f}x")
    print(
        "\nVerdict: "
        + (
            "rolling costs meaningfully more CPU — park per AM's own measure-first clause."
            if rolling_total / baseline_total > 1.5
            else "rolling overhead is modest — worth prototyping in device.py."
        )
    )


if __name__ == "__main__":
    main()
