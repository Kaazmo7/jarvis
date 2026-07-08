"""Milestone E — native always-on voice: the PC as an ambient Jarvis device.

The backend opens the local microphone and speaker directly and runs the whole
hands-free loop (wake word → STT → chat → TTS) with no browser, tab, or
WebSocket. This mirrors device.py's wake/silence state machine, but drives it
against a sounddevice (PortAudio) stream instead of a socket, reusing the same
voice.* / agent.* primitives and the four wake-word tuning constants in Settings.

Off by default behind LOCAL_VOICE_ENABLED; started/cancelled from main.py's
lifespan exactly like _briefing_loop.

Two things worth remembering:

- HALF-DUPLEX. Mic and speaker share a room, so Jarvis would hear its own TTS —
  and the "hey jarvis" inside its own speech — and retrigger. The `capturing`
  gate is held OFF from the moment a command ends through transcribe → chat →
  synthesize → playback, plus a short decay tail after playback, then the queue
  is drained and the wake-word model reset before listening resumes. The tail
  (_PLAYBACK_TAIL_SECONDS) is the thing most likely to need real-world tuning.

- ONE MIC SOURCE AT A TIME. voice.predict_wakeword wraps ONE process-global
  openwakeword model with streaming state (see device.py). This local loop and a
  browser always-listen session would corrupt each other's detection — they are
  mutually exclusive. Not enforced in code (single user, one physical mic in
  practice): the local ear is the default, the browser toggle is for when you're
  sitting at the screen. Don't run both.
"""

import asyncio
import queue
import threading
import wave
import io

import numpy as np

import agent
import voice
from config import get_settings

# How long the mic stays gated off after playback finishes, to let the speaker
# and room decay before listening resumes. Raise this if the reply retriggers
# the wake word on Jarvis's own voice.
_PLAYBACK_TAIL_SECONDS = 0.6


def _parse_device(value: str) -> int | str | None:
    """sounddevice accepts an int index or a name string; "" means default."""
    value = value.strip()
    if not value:
        return None
    return int(value) if value.isdigit() else value


async def run(session_id: str) -> None:
    # Lazy import: sounddevice binds the native PortAudio lib, which can fail to
    # load. The flag is off by default, so a missing/broken PortAudio must not
    # break backend startup or `import local_voice` in main.py.
    try:
        import sounddevice as sd
    except Exception as e:  # ImportError, or a native-load OSError
        print(f"WARNING: local voice disabled — could not import sounddevice: {e}")
        return

    settings = get_settings()
    pcm_q: queue.Queue[bytes] = queue.Queue()
    capturing = threading.Event()

    def callback(indata, frames, time_info, status):  # PortAudio thread
        if capturing.is_set():
            pcm_q.put(indata[:, 0].copy().tobytes())

    try:
        stream = sd.InputStream(
            samplerate=voice.SAMPLE_RATE,
            channels=1,
            dtype="int16",
            blocksize=voice.FRAME_SAMPLES,
            device=_parse_device(settings.audio_input_device),
            callback=callback,
        )
        stream.start()
    except Exception as e:  # PortAudioError, bad device index/name, no mic
        print(f"WARNING: local voice disabled — could not open audio input: {e}")
        return

    print("Local voice active — say 'hey jarvis' to talk.")
    output_device = _parse_device(settings.audio_output_device)

    mode = "listening"  # "listening" | "awake"
    command_buffer = bytearray()
    silence_frames = 0
    command_frames = 0
    capturing.set()

    try:
        while True:
            chunk = await asyncio.to_thread(pcm_q.get)
            samples = np.frombuffer(chunk, dtype=np.int16)
            if len(samples) == 0:
                continue

            if mode == "listening":
                if voice.predict_wakeword(samples) > settings.wakeword_threshold:
                    mode = "awake"
                    command_buffer = bytearray()
                    silence_frames = 0
                    command_frames = 0
                continue

            command_buffer += chunk
            command_frames += 1
            rms = float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))
            silence_frames = silence_frames + 1 if rms < settings.silence_rms_threshold else 0

            if (
                silence_frames >= settings.silence_frames_to_stop
                or command_frames >= settings.max_command_frames
            ):
                # Command finished — gate the mic OFF (half-duplex begins) for the
                # whole transcribe → chat → synthesize → play window.
                capturing.clear()
                pcm = bytes(command_buffer)
                command_buffer = bytearray()
                mode = "listening"

                await _handle_command(pcm, session_id, sd, output_device)

                # Decay tail, then discard everything captured while busy and
                # reset the wake-word model so its own speech can't retrigger.
                await asyncio.sleep(_PLAYBACK_TAIL_SECONDS)
                _drain(pcm_q)
                voice.reset_wakeword()
                silence_frames = 0
                command_frames = 0
                capturing.set()
    except asyncio.CancelledError:
        return
    finally:
        stream.stop()
        stream.close()


async def _handle_command(pcm: bytes, session_id: str, sd, output_device) -> None:
    try:
        text = (await voice.transcribe_pcm(pcm)).strip()
        if not text:
            return  # false wake trigger on background noise — resume listening
        reply = await _chat(text, session_id)
        if not reply:
            return
        wav = await voice.synthesize(reply)
        samples, sample_rate = _wav_to_samples(wav)
        sd.play(samples, sample_rate, device=output_device)
        await asyncio.to_thread(sd.wait)
    except Exception as e:
        print(f"WARNING: local voice command failed: {e}")


async def _chat(text: str, session_id: str) -> str:
    """Run the chat, denying any approval-gated tool (no display to ask on) and
    folding the note into the spoken reply — the speaker-only pattern from
    device.py._deliver."""
    result = await agent.chat(text, session_id)
    denied: list[str] = []
    while result.approval is not None:
        denied.append(result.approval.description)
        result = await agent.resolve_approval(result.approval.id, approved=False)
    reply = result.reply or ""
    if denied:
        reply = (
            "That required approval I can't request on this device: "
            + "; ".join(denied) + ". " + reply
        ).strip()
    return reply


def _wav_to_samples(wav_bytes: bytes) -> tuple[np.ndarray, int]:
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        sample_rate = wf.getframerate()
        frames = wf.readframes(wf.getnframes())
    return np.frombuffer(frames, dtype=np.int16), sample_rate


def _drain(q: queue.Queue) -> None:
    try:
        while True:
            q.get_nowait()
    except queue.Empty:
        pass
