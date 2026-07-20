"""Self-contained replacements for the handful of openwakeword.data helpers
this pipeline needs. openwakeword.data itself pulls in a heavy, fragile
dependency chain (speechbrain/torchaudio/acoustics/...) that doesn't import
cleanly against this project's scipy version (acoustics needs the removed
scipy.special.sph_harm) -- reimplementing the small amount of actual logic
avoids that landmine entirely and keeps this to numpy/scipy/soundfile, which
are already known-good in this venv."""
import random
import wave
from pathlib import Path

import av
import numpy as np
import soundfile as sf

SR = 16000


def decode_any_audio_16k_mono(path: str) -> np.ndarray:
    """Decodes any container/codec PyAV's bundled ffmpeg supports (m4a, mp3,
    wav, ogg, ...) to mono float32 samples at 16kHz -- no system ffmpeg
    needed, same trick voice.py's transcribe() already relies on for
    browser-recorded webm/opus. Lets a user hand off whatever their phone or
    Windows' Voice Recorder actually produced without converting anything
    themselves first."""
    container = av.open(path)
    stream = container.streams.audio[0]
    resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=SR)
    chunks = []
    for frame in container.decode(stream):
        for resampled in resampler.resample(frame):
            chunks.append(resampled.to_ndarray())
    container.close()
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    pcm16 = np.concatenate(chunks, axis=1).flatten()
    return (pcm16.astype(np.float32) / 32768.0)


def convert_to_wav16k(src_path: str, dst_path: str) -> None:
    import scipy.io.wavfile

    samples = decode_any_audio_16k_mono(src_path)
    pcm16 = (samples * 32767).clip(-32768, 32767).astype(np.int16)
    scipy.io.wavfile.write(dst_path, SR, pcm16)


def list_wav_paths(dirs: list[str], min_secs: float, max_secs: float, limit_per_dir: int | None = None) -> list[tuple[str, float]]:
    out: list[tuple[str, float]] = []
    for d in dirs:
        paths = sorted(Path(d).glob("*.wav"))
        if limit_per_dir:
            paths = paths[:limit_per_dir]
        for p in paths:
            try:
                with wave.open(str(p)) as w:
                    dur = w.getnframes() / w.getframerate()
            except (wave.Error, EOFError):
                continue
            if min_secs <= dur <= max_secs:
                out.append((str(p), dur))
    return out


def read_wav_mono16k(path: str, max_secs: float | None = None) -> np.ndarray:
    """float32 samples in [-1, 1], mono, resampled to 16kHz if needed."""
    data, sr = sf.read(path, dtype="float32")
    if data.ndim > 1:
        data = data.mean(axis=1)
    if max_secs is not None:
        data = data[: int(max_secs * sr)]
    if sr != SR:
        idx = np.linspace(0, len(data) - 1, num=max(1, int(len(data) * SR / sr)))
        data = np.interp(idx, np.arange(len(data)), data).astype(np.float32)
    return data


def negative_windows(paths: list[str], clip_size: int, max_secs_per_file: float, batch_size: int):
    """Yields batches of int16 fixed-size (clip_size samples) windows, built by
    concatenating consecutive source files and slicing -- same idea as
    openwakeword.data.stack_clips, without the heavy dependency."""
    buffer = np.zeros(0, dtype=np.float32)
    batch: list[np.ndarray] = []
    for path in paths:
        try:
            clip = read_wav_mono16k(path, max_secs=max_secs_per_file)
        except Exception:
            continue
        buffer = np.concatenate([buffer, clip])
        while len(buffer) >= clip_size:
            window = buffer[:clip_size]
            buffer = buffer[clip_size:]
            batch.append((window * 32767).astype(np.int16))
            if len(batch) >= batch_size:
                yield np.stack(batch)
                batch = []
    if batch:
        yield np.stack(batch)


def mix_positive_with_background(
    positive_path: str,
    background_paths: list[str],
    total_length: int,
    snr_low: float = 5,
    snr_high: float = 15,
) -> np.ndarray:
    """Places the positive clip so it ends within 0-200ms of the window's end
    (per the reference recipe -- teaches the model to fire right after the
    wake word, not partway through it), fills the rest with a random
    background clip mixed at a random SNR, with random volume jitter."""
    fg = read_wav_mono16k(positive_path)
    fg = fg[:total_length]
    jitter = int(random.uniform(0, 0.2) * SR)
    start = max(0, total_length - (len(fg) + jitter))

    bg_path = random.choice(background_paths)
    bg = read_wav_mono16k(bg_path, max_secs=total_length / SR + 1)
    if len(bg) < total_length:
        reps = total_length // max(1, len(bg)) + 1
        bg = np.tile(bg, reps)
    bg_offset = random.randint(0, max(0, len(bg) - total_length))
    bg = bg[bg_offset : bg_offset + total_length]
    if len(bg) < total_length:
        bg = np.pad(bg, (0, total_length - len(bg)))

    fg_power = np.mean(fg**2) + 1e-9
    bg_power = np.mean(bg**2) + 1e-9
    snr_db = random.uniform(snr_low, snr_high)
    target_bg_power = fg_power / (10 ** (snr_db / 10))
    bg = bg * np.sqrt(target_bg_power / bg_power)

    mixed = bg.copy()
    mixed[start : start + len(fg)] += fg
    volume = random.uniform(0.5, 1.0)
    mixed = np.clip(mixed * volume, -1.0, 1.0)
    return (mixed * 32767).astype(np.int16)
