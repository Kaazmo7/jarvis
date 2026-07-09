"""Jarvis voice satellite (Milestone F) — a thin, dumb ear/mouth.

The backend owns the whole hands-free loop (wake word -> STT -> chat -> TTS)
behind the /device WebSocket. This client just streams microphone audio in and
plays the reply audio out — so any machine that can run Python + PortAudio (a
Raspberry Pi, or this laptop for testing) becomes a full Jarvis in that room.

It is essentially backend/local_voice.py's audio I/O pointed at the socket
instead of at in-process calls: same 16kHz mono int16, 1280-sample/80ms frame
contract the browser (pcm-worklet.js) and the local ear already use.

Streaming + barge-in (Milestone K): the server streams the reply as several
"speak" chunks (one per sentence) closed by "speak_done" — a player task plays
them in order and reports one "playback_done" after the last. Capture STAYS ON
during playback: the server feeds those frames to its wake-word model so saying
"hey jarvis" mid-reply barges in — it answers "stop_playback" (kill current
audio, drop the queue, no playback_done) and goes straight to command capture.
Echo safety: mic capture is gated off only for a short decay tail after
playback, and the server resets its wake-word model before listening resumes.
Only one mic source may stream at a time (the server's wake-word model is
process-global), so don't also run the PC's local ear or a browser
always-listen session against the same backend.

Setup:
    cp config.sample config      # then fill in JARVIS_URL + JARVIS_DEVICE_TOKEN
    pip install -r requirements.txt
    python satellite.py
"""

import asyncio
import base64
import io
import json
import os
import queue
import threading
import wave
from pathlib import Path

import numpy as np
import websockets

SAMPLE_RATE = 16000
FRAME_SAMPLES = 1280  # 80ms at 16kHz — the frame size the server's wake word expects
RECONNECT_SECONDS = 5
# Mic stays gated off this long after playback so the speaker/room decay can't
# retrigger the wake word. Raise it if replies retrigger. Mirrors local_voice.py.
PLAYBACK_TAIL_SECONDS = 0.6


def _load_config() -> None:
    """Merge KEY=VALUE lines from ./config into the environment (env wins)."""
    path = Path(__file__).parent / "config"
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def _parse_device(value: str | None) -> int | str | None:
    """sounddevice accepts an int index or a name string; blank = default."""
    value = (value or "").strip()
    if not value:
        return None
    return int(value) if value.isdigit() else value


def _wav_to_samples(wav_bytes: bytes) -> tuple[np.ndarray, int]:
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        rate = wf.getframerate()
        frames = wf.readframes(wf.getnframes())
    return np.frombuffer(frames, dtype=np.int16), rate


def _drain(q: "queue.Queue") -> None:
    try:
        while True:
            q.get_nowait()
    except queue.Empty:
        pass


def _drain_wavs(q: "asyncio.Queue") -> None:
    while not q.empty():
        q.get_nowait()


async def _sender(ws, pcm_q: "queue.Queue") -> None:
    """Ship mic frames to the server as they arrive (binary frames)."""
    while True:
        frame = await asyncio.to_thread(pcm_q.get)
        await ws.send(frame)


async def _handle(msg: dict, sd, wav_q: "asyncio.Queue") -> None:
    kind = msg.get("type")
    if kind == "speak":
        # Chunks can arrive while earlier ones are still playing (the server
        # streams the reply sentence-by-sentence) — queue for the player task.
        wav_q.put_nowait(_wav_to_samples(base64.b64decode(msg["audio_b64"])))
    elif kind == "speak_done":
        wav_q.put_nowait(None)  # the player's "reply finished" sentinel
    elif kind == "stop_playback":
        # Barge-in: kill current audio and everything queued. No playback_done
        # for an interrupted reply — the server already moved on to listening.
        _drain_wavs(wav_q)
        sd.stop()
    elif kind == "state":
        print(f"[{msg.get('value')}]")
    elif kind == "display":
        print(f"{msg.get('role')}: {msg.get('text', '')}")
    elif kind == "error":
        print(f"error: {msg.get('message')}")
    # state/display are informational on a headless satellite; everything else
    # (reserved types, events) is ignored.


async def _player(ws, sd, wav_q: "asyncio.Queue", pcm_q: "queue.Queue",
                  capturing: threading.Event, output_device) -> None:
    """Play queued speak chunks in order. Capture stays ON while playing (the
    server needs those frames for barge-in detection); only the decay tail
    after the whole reply gates the mic, then playback_done releases the
    server's echo gate."""
    while True:
        item = await wav_q.get()
        if item is None:
            capturing.clear()
            await asyncio.sleep(PLAYBACK_TAIL_SECONDS)
            _drain(pcm_q)
            capturing.set()
            await ws.send(json.dumps({"type": "playback_done"}))
            continue
        samples, rate = item
        await asyncio.to_thread(_play, sd, samples, rate, output_device)


def _play(sd, samples, rate, output_device) -> None:
    sd.play(samples, rate, device=output_device)
    sd.wait()


async def _session(sd, ws_url: str, pcm_q: "queue.Queue", capturing: threading.Event,
                   output_device) -> None:
    async with websockets.connect(ws_url, max_size=None) as ws:
        await ws.send(json.dumps({"type": "hello", "capabilities": ["mic", "speaker"]}))
        print("Connected — say 'hey jarvis'.")
        _drain(pcm_q)
        capturing.set()
        wav_q: asyncio.Queue = asyncio.Queue()
        sender = asyncio.create_task(_sender(ws, pcm_q))
        player = asyncio.create_task(_player(ws, sd, wav_q, pcm_q, capturing, output_device))
        try:
            async for message in ws:
                if isinstance(message, bytes):
                    continue  # the server never sends binary
                await _handle(json.loads(message), sd, wav_q)
        finally:
            sender.cancel()
            player.cancel()


async def run() -> None:
    # Lazy import so a missing/broken PortAudio fails here with a clear message
    # rather than at import time (same as backend/local_voice.py).
    try:
        import sounddevice as sd
    except Exception as e:
        print(f"ERROR: could not import sounddevice: {e}")
        return

    url = os.environ.get("JARVIS_URL", "").rstrip("/")
    token = os.environ.get("JARVIS_DEVICE_TOKEN", "")
    if not url or not token:
        print("ERROR: set JARVIS_URL and JARVIS_DEVICE_TOKEN (in ./config or the environment).")
        return
    ws_url = f"{url}/device?token={token}"

    input_device = _parse_device(os.environ.get("AUDIO_INPUT_DEVICE"))
    output_device = _parse_device(os.environ.get("AUDIO_OUTPUT_DEVICE"))

    pcm_q: queue.Queue[bytes] = queue.Queue()
    capturing = threading.Event()

    def callback(indata, frames, time_info, status):  # PortAudio thread
        if capturing.is_set():
            pcm_q.put(indata[:, 0].copy().tobytes())

    try:
        stream = sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="int16",
            blocksize=FRAME_SAMPLES, device=input_device, callback=callback,
        )
        stream.start()
    except Exception as e:
        print(f"ERROR: could not open audio input: {e}")
        return

    try:
        while True:  # reconnect loop
            capturing.clear()
            try:
                await _session(sd, ws_url, pcm_q, capturing, output_device)
            except Exception as e:
                print(f"Connection lost: {e}")
            print(f"Reconnecting in {RECONNECT_SECONDS}s...")
            await asyncio.sleep(RECONNECT_SECONDS)
    finally:
        stream.stop()
        stream.close()


if __name__ == "__main__":
    _load_config()
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass
