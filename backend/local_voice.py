"""Milestone E — native always-on voice: the PC as an ambient Jarvis device.

The backend opens the local microphone and speaker directly and runs the whole
hands-free loop (wake word → STT → chat → TTS) with no browser, tab, or
WebSocket. This mirrors device.py's wake/silence state machine, but drives it
against a sounddevice (PortAudio) stream instead of a socket, reusing the same
voice.* / agent.* primitives and the wake-word tuning constants in Settings.

Off by default behind LOCAL_VOICE_ENABLED; started/cancelled from main.py's
lifespan exactly like _briefing_loop.

Milestone K made the reply streaming and interruptible:

- STREAMING TTS. The reply is consumed from agent.stream_chat token-by-token,
  split into sentences (voice.pop_sentences), and each sentence is synthesized
  and played while the rest is still generating — first audio starts after the
  first sentence instead of after the whole reply. A synth worker stays one
  sentence ahead of the player so inter-sentence gaps are minimal.

- WAKE-WORD BARGE-IN. Saying "hey jarvis" while Jarvis is speaking stops
  playback and starts listening for the follow-up command. While a reply is
  audibly playing, mic frames feed ONLY the wake-word model (never command
  capture) against the higher bargein_threshold — Jarvis's own TTS is just
  ordinary non-wake speech to openwakeword, so no echo cancellation is needed.
  This replaces the old hard half-duplex gate DURING playback; outside the
  barge-in window (transcribe → generation before first audio, and the decay
  tail after playback) frames are still discarded, and the queue is drained +
  the wake-word model reset before listening resumes, so Jarvis's own speech
  can't retrigger the wake word. bargein_threshold and _PLAYBACK_TAIL_SECONDS
  are the knobs most likely to need real-world tuning.

- BARE STOP. While a reply is audibly playing, a short rolling speech sample
  is also checked for the standalone phrases "stop" and "cancel". This gives
  the local PC an immediate hands-free cancel without making normal room audio
  an always-on command channel. The existing wake-word barge-in remains the
  path for stopping a reply *and* giving the next command.

Milestone X — follow-up window: with FOLLOWUP_WINDOW_SECONDS > 0, after a
spoken reply finishes (playback + decay tail) the machine parks in "followup"
instead of "listening": the first voiced frame (RMS over the silence threshold)
starts command capture directly — no wake word — and a silent window falls back
to wake-word listening. Mirrors device.py's server-side machine, which covers
the browser and satellites.

- ONE MIC SOURCE AT A TIME. voice.predict_wakeword wraps ONE process-global
  openwakeword model with streaming state (see device.py). This local loop and a
  browser always-listen session would corrupt each other's detection — they are
  mutually exclusive. Not enforced in code (single user, one physical mic in
  practice): the local ear is the default, the browser toggle is for when you're
  sitting at the screen. Don't run both.
"""

import asyncio
import io
import queue
import time
import wave

import numpy as np

import agent
import local_actions
import memory
import voice
from config import get_settings

# How long mic input keeps being discarded after playback finishes, to let the
# speaker and room decay before listening resumes. Raise this if the tail end
# of a reply retriggers the wake word.
_PLAYBACK_TAIL_SECONDS = 0.6
_RETRY_SECONDS = 5
# Keep just enough recent audio for Whisper to recognize a one-word command.
_STOP_WINDOW_BYTES = voice.SAMPLE_RATE * 2 * 2
_STOP_MIN_BYTES = voice.SAMPLE_RATE * 2 * 3 // 4
_STOP_CHECK_SECONDS = 0.6
_STATUS = {"state": "off", "detail": ""}
_STOP_REQUESTED = False


def status() -> dict[str, str]:
    return dict(_STATUS)


def _set_status(state: str, detail: str = "") -> None:
    _STATUS.update(state=state, detail=detail)


def request_stop() -> bool:
    """Ask the local audio loop to stop its current spoken reply.

    The loop owns sounddevice and the command task, so this is a tiny
    thread-safe flag rather than trying to stop PortAudio from an HTTP task.
    """
    global _STOP_REQUESTED
    if _STATUS["state"] != "speaking":
        return False
    _STOP_REQUESTED = True
    return True


class _Command:
    """One in-flight command pipeline, shared between the mic loop (which does
    barge-in detection) and the pipeline task."""

    def __init__(self):
        self.task: asyncio.Task | None = None
        self.playing = False  # audio audibly playing — the barge-in window
        self.interrupted = False  # set by the mic loop on barge-in, checked by the player
        self.spoken: list[str] = []  # sentences already played (for the interrupt save)
        self.saved = False  # assistant reply already written to memory by the agent


async def _speak_direct(cmd: _Command, text: str, sd, output_device) -> None:
    """Speak a deterministic local-action prompt/result without an LLM turn."""
    _set_status("synthesizing", "Preparing the spoken response.")
    wav = await voice.synthesize(text)
    samples, sample_rate = _wav_to_samples(wav)
    cmd.playing = True
    _set_status("speaking")
    cmd.spoken.append(text)
    sd.play(samples, sample_rate, device=output_device)
    await asyncio.to_thread(sd.wait)


def _parse_device(value: str) -> int | str | None:
    """sounddevice accepts an int index or a name string; "" means default."""
    value = value.strip()
    if not value:
        return None
    return int(value) if value.isdigit() else value


async def run(session_id: str) -> None:
    """Keep the room microphone alive across unplug/replug and driver faults."""
    while True:
        try:
            await _run_once(session_id)
        except asyncio.CancelledError:
            _set_status("off")
            raise
        except Exception as e:
            _set_status("error", str(e))
            print(f"WARNING: local voice loop crashed; retrying in {_RETRY_SECONDS}s: {e}")
        await asyncio.sleep(_RETRY_SECONDS)


async def _run_once(session_id: str) -> None:
    global _STOP_REQUESTED
    # Lazy import: sounddevice binds the native PortAudio lib, which can fail to
    # load. The flag is off by default, so a missing/broken PortAudio must not
    # break backend startup or `import local_voice` in main.py.
    try:
        import sounddevice as sd
    except Exception as e:  # ImportError, or a native-load OSError
        _set_status("error", f"sounddevice unavailable: {e}")
        print(f"WARNING: local voice disabled — could not import sounddevice: {e}")
        return

    pcm_q: queue.Queue[bytes] = queue.Queue()

    def callback(indata, frames, time_info, status):  # PortAudio thread
        pcm_q.put(indata[:, 0].copy().tobytes())

    try:
        stream = sd.InputStream(
            samplerate=voice.SAMPLE_RATE,
            channels=1,
            dtype="int16",
            blocksize=voice.FRAME_SAMPLES,
            device=_parse_device(get_settings().audio_input_device),
            callback=callback,
        )
        stream.start()
    except Exception as e:  # PortAudioError, bad device index/name, no mic
        _set_status("error", f"microphone unavailable: {e}")
        print(f"WARNING: local voice disabled — could not open audio input: {e}")
        return

    print("Local voice active — say 'hey jarvis' to talk.")
    _set_status("listening")
    output_device = _parse_device(get_settings().audio_output_device)

    mode = "listening"  # "listening" | "awake" | "followup" (Milestone X)
    command_buffer = bytearray()
    silence_frames = 0
    command_frames = 0
    followup_frames = 0  # frames left in the follow-up window
    cmd: _Command | None = None
    stop_buffer = bytearray()
    stop_task: asyncio.Task[bool] | None = None
    last_stop_check = 0.0
    pending_state: dict[str, local_actions.PendingLocalAction | None] = {"action": None}

    try:
        while True:
            chunk = await asyncio.to_thread(pcm_q.get)
            samples = np.frombuffer(chunk, dtype=np.int16)
            if len(samples) == 0:
                continue
            settings = get_settings()  # per-frame so barge-in toggles apply without restart
            if settings.local_voice_muted:
                _set_status("muted")
                continue
            if _STATUS["state"] == "muted":
                _set_status("listening")

            if cmd is not None:
                if not cmd.task.done():
                    # Busy — frames are discarded, except while a reply is
                    # audibly playing: then they feed the wake-word model and
                    # a deliberately narrow "stop" / "cancel" recognizer.
                    if _STOP_REQUESTED:
                        _STOP_REQUESTED = False
                        if cmd.playing:
                            cmd.interrupted = True
                            sd.stop()
                            cmd.task.cancel()
                            if stop_task is not None:
                                stop_task.cancel()
                                stop_task = None
                            if cmd.spoken and not cmd.saved:
                                await memory.save_message(
                                    session_id, "assistant", " ".join(cmd.spoken) + " [interrupted]"
                                )
                            cmd = None
                            stop_buffer = bytearray()
                            _drain(pcm_q)
                            voice.reset_wakeword()
                            mode = "listening"
                            continue
                    if stop_task is not None and stop_task.done():
                        try:
                            said_stop = stop_task.result()
                        except Exception as exc:
                            print(f"WARNING: playback stop check failed: {exc}")
                            said_stop = False
                        stop_task = None
                        if said_stop and cmd.playing:
                            cmd.interrupted = True
                            sd.stop()
                            cmd.task.cancel()
                            if cmd.spoken and not cmd.saved:
                                await memory.save_message(
                                    session_id, "assistant", " ".join(cmd.spoken) + " [interrupted]"
                                )
                            cmd = None
                            stop_buffer = bytearray()
                            _drain(pcm_q)
                            voice.reset_wakeword()
                            # Unlike wake-word barge-in, a bare "stop" does
                            # not imply that the next words are a command.
                            mode = "listening"
                            continue

                    if cmd.playing and settings.bare_stop_enabled:
                        stop_buffer += chunk
                        if len(stop_buffer) > _STOP_WINDOW_BYTES:
                            del stop_buffer[:-_STOP_WINDOW_BYTES]
                        now = time.monotonic()
                        if (
                            stop_task is None
                            and len(stop_buffer) >= _STOP_MIN_BYTES
                            and now - last_stop_check >= _STOP_CHECK_SECONDS
                        ):
                            # Transcription is off the event loop. Only one
                            # check may run at once so it cannot compete with
                            # the main command or build up CPU work.
                            stop_task = asyncio.create_task(voice.is_stop_command(bytes(stop_buffer)))
                            last_stop_check = now

                    if (
                        cmd.playing
                        and settings.bargein_enabled
                        and voice.predict_wakeword(samples) > settings.bargein_threshold
                    ):
                        cmd.interrupted = True
                        sd.stop()
                        cmd.task.cancel()
                        if stop_task is not None:
                            stop_task.cancel()
                            stop_task = None
                        if cmd.spoken and not cmd.saved:
                            # The stream was cancelled before agent saved the
                            # reply — keep history coherent with what was heard.
                            await memory.save_message(
                                session_id, "assistant", " ".join(cmd.spoken) + " [interrupted]"
                            )
                        cmd = None
                        _drain(pcm_q)
                        voice.reset_wakeword()
                        mode = "awake"  # the wake phrase was just spoken — capture the command
                        command_buffer = bytearray()
                        silence_frames = 0
                        command_frames = 0
                        stop_buffer = bytearray()
                    continue
                finished = cmd
                cmd = None  # pipeline finished (it drained + reset before exiting)
                _STOP_REQUESTED = False
                if stop_task is not None:
                    stop_task.cancel()
                    stop_task = None
                stop_buffer = bytearray()
                _set_status("listening")
                # Milestone X — a reply was actually spoken: open the follow-up
                # window so the next command needs no wake word. Empty-transcript
                # and failed pipelines (nothing spoken) fall back to listening;
                # barge-in never reaches here (it clears cmd in its own branch).
                pending = pending_state["action"]
                pending_seconds = max(0.0, pending.expires_at - time.monotonic()) if pending else 0.0
                if (settings.followup_window_seconds > 0 or pending_seconds > 0) and finished.spoken:
                    mode = "followup"
                    followup_frames = max(
                        1,
                        int(max(settings.followup_window_seconds, pending_seconds) * voice.SAMPLE_RATE / voice.FRAME_SAMPLES),
                    )
                    command_buffer = bytearray()
                    silence_frames = 0
                    command_frames = 0
                    continue

            if mode == "followup":
                rms = float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))
                if rms >= settings.silence_rms_threshold:
                    mode = "awake"  # speech began — capture it, this frame included
                    command_buffer = bytearray(chunk)
                    silence_frames = 0
                    command_frames = 1
                    continue
                followup_frames -= 1
                if followup_frames <= 0:
                    mode = "listening"  # silent window — back to wake-word listening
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
                pcm = bytes(command_buffer)
                command_buffer = bytearray()
                mode = "listening"
                cmd = _Command()
                _set_status("transcribing", "Turning your request into text.")
                cmd.task = asyncio.create_task(
                    _run_command(cmd, pcm, session_id, sd, output_device, pcm_q, pending_state)
                )
    except asyncio.CancelledError:
        return
    finally:
        if stop_task is not None:
            stop_task.cancel()
        stream.stop()
        stream.close()


async def _run_command(cmd: _Command, pcm: bytes, session_id: str, sd, output_device,
                       pcm_q: queue.Queue, pending_state: dict) -> None:
    try:
        _set_status("transcribing", "Turning your request into text.")
        text = (await voice.transcribe_pcm(pcm)).strip()
        if text:  # empty = false wake trigger on background noise
            resolved = await local_actions.resolve(text, pending_state["action"])
            if resolved is not None:
                reply, pending_state["action"] = resolved
                await _speak_direct(cmd, reply, sd, output_device)
            else:
                requested = local_actions.request(text)
                if requested is not None:
                    pending_state["action"] = requested
                    await _speak_direct(cmd, local_actions.prompt(requested), sd, output_device)
                else:
                    await _stream_reply(cmd, text, session_id, sd, output_device)
    except asyncio.CancelledError:
        raise  # barge-in — the mic loop already stopped audio, drained, and reset
    except Exception as e:
        print(f"WARNING: local voice command failed: {e}")
    # Normal end: decay tail, then discard everything captured while busy and
    # reset the wake-word model so its own speech can't retrigger.
    await asyncio.sleep(_PLAYBACK_TAIL_SECONDS)
    _drain(pcm_q)
    voice.reset_wakeword()


async def _stream_reply(cmd: _Command, text: str, session_id: str, sd, output_device) -> None:
    """Consume agent.stream_chat, synthesizing and playing sentence-by-sentence.

    Approval-gated tools are denied (no display to ask on) and the note folded
    into the spoken reply — the speaker-only pattern from device.py._deliver;
    the continuation after a deny arrives as one ChatResult, so it degrades to
    whole-reply (non-streamed) delivery.
    """
    sentence_q: asyncio.Queue[str | None] = asyncio.Queue()
    wav_q: asyncio.Queue[tuple[str, bytes] | None] = asyncio.Queue(maxsize=2)
    _set_status("thinking", "Generating an answer.")
    synth = asyncio.create_task(_synth_worker(sentence_q, wav_q))
    player = asyncio.create_task(_play_worker(cmd, wav_q, sd, output_device))
    buffer = ""
    try:
        async for event in agent.stream_chat(text, session_id):
            kind = event["type"]
            if kind == "token":
                buffer += event["text"]
                sentences, buffer = voice.pop_sentences(buffer)
                for sentence in sentences:
                    sentence_q.put_nowait(sentence)
            elif kind == "approval":
                denied = [event["description"]]
                result = await agent.resolve_approval(event["id"], approved=False)
                while result.approval is not None:
                    denied.append(result.approval.description)
                    result = await agent.resolve_approval(result.approval.id, approved=False)
                cmd.saved = True  # resolve_approval saved the assistant reply
                buffer += (
                    " That required approval I can't request on this device: "
                    + "; ".join(denied) + ". " + (result.reply or "")
                )
                break
            elif kind == "done":
                cmd.saved = True  # _stream_rounds saved the full reply
            elif kind == "error":
                cmd.saved = True  # the fallback message was saved too — speak it
                buffer += " " + event["message"]
        sentences, rest = voice.pop_sentences(buffer)
        for sentence in sentences:
            sentence_q.put_nowait(sentence)
        if rest.strip():
            sentence_q.put_nowait(rest.strip())
        sentence_q.put_nowait(None)
        await synth
        await player
    except BaseException:
        # Cancellation (barge-in) or a mid-stream failure — either way the
        # workers must not be left waiting on their queues.
        synth.cancel()
        player.cancel()
        raise


async def _synth_worker(sentence_q: asyncio.Queue, wav_q: asyncio.Queue) -> None:
    """Synthesize sentences in order, staying ahead of the player — wav_q's
    maxsize bounds how far ahead (wasted work if barge-in cancels the rest)."""
    while True:
        text = await sentence_q.get()
        if text is None:
            await wav_q.put(None)
            return
        if _STATUS["state"] != "speaking":
            _set_status("synthesizing", "Preparing the first spoken response.")
        wav = await voice.synthesize(text)
        await wav_q.put((text, wav))


async def _play_worker(cmd: _Command, wav_q: asyncio.Queue, sd, output_device) -> None:
    while True:
        item = await wav_q.get()
        if item is None:
            return
        text, wav = item
        if cmd.interrupted:  # barge-in landed between chunks — don't start another
            return
        samples, sample_rate = _wav_to_samples(wav)
        # The barge-in window opens with the first audible audio and stays open
        # through inter-sentence gaps (playing is never cleared mid-reply).
        cmd.playing = True
        _set_status("speaking", "Speaking — say stop or cancel to interrupt.")
        cmd.spoken.append(text)
        sd.play(samples, sample_rate, device=output_device)
        await asyncio.to_thread(sd.wait)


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
