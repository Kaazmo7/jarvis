"""Validate a single-speaker Piper dataset before the expensive training step.

The input follows Piper's LJSpeech layout: metadata.csv (id|transcript) and
wav/<id>.wav. This script deliberately does not alter original recordings.
"""

from __future__ import annotations

import argparse
import csv
import sys
import wave
from pathlib import Path


def validate(dataset: Path) -> list[str]:
    errors: list[str] = []
    metadata = dataset / "metadata.csv"
    wav_dir = dataset / "wav"
    if not metadata.is_file():
        return [f"Missing {metadata}"]
    if not wav_dir.is_dir():
        return [f"Missing {wav_dir}"]

    seen: set[str] = set()
    with metadata.open("r", encoding="utf-8", newline="") as file:
        rows = list(csv.reader(file, delimiter="|"))
    if not rows:
        return ["metadata.csv has no rows"]

    total_seconds = 0.0
    for line, row in enumerate(rows, start=1):
        if len(row) != 2:
            errors.append(f"line {line}: expected id|transcript")
            continue
        utterance_id, transcript = (part.strip() for part in row)
        if not utterance_id or Path(utterance_id).name != utterance_id:
            errors.append(f"line {line}: id must be a simple filename stem")
            continue
        if utterance_id in seen:
            errors.append(f"line {line}: duplicate id {utterance_id!r}")
        seen.add(utterance_id)
        if not transcript:
            errors.append(f"line {line}: transcript is empty")
        wav_path = wav_dir / f"{utterance_id}.wav"
        if not wav_path.is_file():
            errors.append(f"line {line}: missing {wav_path.relative_to(dataset)}")
            continue
        try:
            with wave.open(str(wav_path), "rb") as wav:
                if wav.getnchannels() != 1:
                    errors.append(f"line {line}: {wav_path.name} must be mono")
                if wav.getsampwidth() != 2:
                    errors.append(f"line {line}: {wav_path.name} must be 16-bit PCM WAV")
                seconds = wav.getnframes() / wav.getframerate()
                total_seconds += seconds
                if not 1.0 <= seconds <= 15.0:
                    errors.append(f"line {line}: {wav_path.name} is {seconds:.1f}s; use 1–15 second clips")
        except (wave.Error, EOFError) as exc:
            errors.append(f"line {line}: unreadable WAV {wav_path.name}: {exc}")

    if total_seconds < 30 * 60:
        errors.append(f"Only {total_seconds / 60:.1f} minutes of audio; collect at least 30 minutes")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate an authorized Piper voice dataset")
    parser.add_argument("dataset", type=Path, help="folder containing metadata.csv and wav/")
    args = parser.parse_args()
    errors = validate(args.dataset)
    if errors:
        print("Dataset is not ready:", file=sys.stderr)
        print("\n".join(f"- {error}" for error in errors), file=sys.stderr)
        return 1
    print("Dataset is ready for Piper preprocessing.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
