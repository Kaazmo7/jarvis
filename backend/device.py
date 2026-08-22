"""Milestone B — the /device WebSocket protocol handler.

Any hardware that can stream mic audio and play/render what it's told is a
full Jarvis: the backend owns the whole hands-free loop (audio in → wake word
→ STT → chat → speak out), which used to live client-side in page.tsx.

Wire protocol — all JSON messages are single text frames; the ONLY binary
frames are inbound mic audio (16kHz mono int16 PCM, 1280-sample/80ms chunks,
same as the old /voice/listen):

  inbound:  {"type": "hello", "capabilities": ["mic","speaker","display","camera"],
             "wakeword": "local"?}
                — required first message. Milestone AK: an optional
                "wakeword": "local" declares the device runs its own wake-word
                model and streams only from a local detection; the server then
                skips its wake phase for that connection (inbound frames are
                command capture directly) and never runs the shared wake model
                for it, so multiple such devices can coexist.
            binary PCM frame (requires the mic capability)
            {"type": "text", "text": ...} — typed input for dumb devices
            {"type": "wake"} — Milestone AK: a local-wakeword device detected the
                wake phrase during a playing reply (barge-in). Ignored unless a
                reply is playing; the initial command arrives as frames, not this.
            {"type": "approval_response", "id": ..., "approved": bool}
            {"type": "playback_done"} — a speaker device reports it finished
                playing ALL received "speak" audio (sent once, after it has
                seen "speak_done" and its queue is empty). The server holds the
                connection busy from when it sends audio until this arrives —
                but during that window mic frames feed the wake-word model for
                barge-in (Milestone K) instead of being dropped outright.
                After it, with FOLLOWUP_WINDOW_SECONDS > 0, the server listens
                for a follow-up command with no wake word (Milestone X) —
                invisible on the wire, clients need no change.
            (image_frame and button are reserved for later milestones — until
            then they fall through to the unknown-type error like anything else)

  outbound: {"type": "state", "value": "listening"|"awake"|"processing"} — mic devices
            {"type": "display", "role": "user"|"jarvis", "text", "tools_used", "images"}
            {"type": "speak", "audio_b64": <base64 WAV>} — speaker devices.
                Milestone K: may arrive several times per reply (one chunk per
                sentence, streamed as the reply generates); play them in order.
            {"type": "speak_done"} — no more speak chunks are coming for this
                reply; reply with playback_done once everything has played.
            {"type": "stop_playback"} — barge-in: the user said the wake phrase
                mid-reply. Stop current audio, discard queued chunks, do NOT
                send playback_done; a "state": "awake" follows.
            {"type": "approval", "id", "description"} — display devices
            {"type": "reminder"|"briefing"|"task_result", ...} — events.py
                deliverables passed through unchanged (display devices only:
                get_due_* marks rows delivered on publish, and a device that
                can't render them would silently eat them)
            {"type": "timer_set"|"timer_done"|"timer_cancelled", ...} —
                Milestone Y timer events, same display-device pass-through
                (the HUD renders a countdown pill from them)
            {"type": "error", "message": ...}

Milestone AJ — spoken announcements: with ANNOUNCE_ENABLED, speaker-capable
devices additionally get deliverable events (reminders, briefings, task
results, timer chimes) as synthesized "speak" pushes through the normal
speak/speak_done/playback_done machinery. Announcements never interrupt an
in-flight exchange — they queue until the connection is idle. No client
changes: unprompted speak chunks play exactly like reply audio.
"""

import asyncio
import base64
import json

import numpy as np

import agent
import events
import llm
import memory
import voice
from config import get_settings
from ratelimit import came_via_tunnel

KNOWN_CAPABILITIES = {"mic", "speaker", "display", "camera"}

# Safety net: if a speaker device never reports playback_done (a client bug that
# stays connected), force the connection idle after this long so it isn't wedged
# busy forever. A crashed client disconnects and is cleaned up by the reader loop
# instead, so this only covers the stuck-but-connected case.
_PLAYBACK_TIMEOUT_SECONDS = 60


class DeviceConnection:
    """One connected device. send_json is the only way anything writes to the
    socket — the lock makes each message atomic across the three senders
    (reader loop, chat task, events.publish)."""

    def __init__(self, websocket, capabilities: set[str], remote: bool = False,
                 local_wakeword: bool = False):
        self.ws = websocket
        self.capabilities = capabilities
        self.remote = remote  # handshake came through the public tunnel (Milestone J)
        # Milestone AK — the device runs its own wake-word model (openWakeWord on
        # a Pi) and streams only from a local detection. The server never runs
        # voice.predict_wakeword for it: inbound frames are command capture
        # directly, and barge-in arrives as a {"type": "wake"} control message.
        # Because such a connection never touches the process-global wake model,
        # multiple local-wakeword satellites can coexist (the single-mic
        # constraint only ever applied to server-side detection).
        self.local_wakeword = local_wakeword
        self._send_lock = asyncio.Lock()
        # chat orchestration
        self.busy = False
        self.pending_approval_id: str | None = None
        self.task: asyncio.Task | None = None  # strong ref — create_task alone is weak
        # half-duplex echo gate (Milestone F): after sending "speak" the server
        # stays busy until the device sends "playback_done". epoch tags each
        # playback so a stale timeout guard can't force-idle a newer one.
        self.awaiting_playback = False
        self.playback_epoch = 0
        self.playback_guard: asyncio.Task | None = None
        # Milestone K — streaming TTS + barge-in
        self.speaking = False  # speak chunks outstanding at the device (the barge-in window)
        self.interrupted = False  # barge-in landed — abort any further speak sends
        self.spoken: list[str] = []  # sentences sent this delivery (for the interrupt save)
        self.stream_saved = True  # the agent already wrote the reply to memory
        # wake-word machine (lifted from the old /voice/listen endpoint).
        # voice.predict_wakeword wraps ONE process-global openwakeword model
        # with internal streaming state — two simultaneously-streaming mic
        # devices would corrupt each other's detection. Accepted: single user,
        # one physical mic in practice.
        self.mode = "listening"  # "listening" | "awake" | "followup" (Milestone X)
        self.command_buffer = bytearray()
        self.silence_frames = 0
        self.command_frames = 0
        # Milestone X — frames left in the follow-up window (>0 only while
        # mode == "followup"). Server-internal: on the wire, followup still
        # reports "listening" — clients need no protocol change.
        self.followup_frames = 0
        # Milestone AJ — spoken announcements waiting for the connection to go
        # idle (never interrupt an in-flight exchange).
        self.announce_queue: list[str] = []

    def has(self, capability: str) -> bool:
        return capability in self.capabilities

    async def send_json(self, payload: dict) -> None:
        async with self._send_lock:
            await self.ws.send_json(payload)


async def handle(websocket, session_id: str) -> None:
    """Run one device connection. The caller has already authenticated and
    accept()ed the socket."""
    conn = await _handshake(websocket)
    if conn is None:
        return
    conn.remote = came_via_tunnel(websocket.headers)
    announcer = None
    if conn.has("display"):
        events.subscribe(conn)
        events.notify()  # flush any backlog that accumulated while nobody was connected
    if conn.has("speaker") and get_settings().announce_enabled:
        # Milestone AJ — decided at handshake, not per event: a subscribed
        # announcer that dropped events while "off" would still mark rows
        # delivered (has_subscribers() gates the drain), silently eating them.
        # Toggling ANNOUNCE_ENABLED therefore applies to new connections.
        announcer = _Announcer(conn)
        events.subscribe(announcer)
        events.notify()
    try:
        if conn.has("mic"):
            await conn.send_json({"type": "state", "value": "listening"})
        # Single reader loop — raw receive() because both binary (audio) and
        # text (JSON) frames arrive here, and receive_bytes/receive_text each
        # reject the other kind. Never blocks on a chat: chats run as tasks so
        # the socket keeps draining even through a minutes-long LLM round.
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break
            if message.get("bytes") is not None:
                if not await _handle_audio(conn, message["bytes"], session_id):
                    break
            elif message.get("text"):
                await _handle_json(conn, message["text"], session_id)
    finally:
        # In-flight chat tasks are NOT cancelled — the exchange already
        # happened and belongs in memory (same reasoning as briefing chats);
        # their sends to the dead socket fail into _fail/_set_idle harmlessly.
        # Milestone S — but an unanswered approval left a _PENDING entry (holding
        # this connection's _ChatState); drop it so it doesn't linger until TTL.
        if conn.pending_approval_id:
            agent.discard_pending(conn.pending_approval_id)
        events.unsubscribe(conn)
        if announcer is not None:
            events.unsubscribe(announcer)


async def _handshake(websocket) -> DeviceConnection | None:
    message = await websocket.receive()
    if message["type"] == "websocket.disconnect":
        return None
    try:
        hello = json.loads(message.get("text") or "")
    except json.JSONDecodeError:
        hello = None
    capabilities = set(hello.get("capabilities") or []) if isinstance(hello, dict) else set()
    if (
        not isinstance(hello, dict)
        or hello.get("type") != "hello"
        or not isinstance(hello.get("capabilities"), list)
        or not capabilities <= KNOWN_CAPABILITIES
    ):
        await websocket.send_json(
            {"type": "error", "message": "expected a hello message declaring known capabilities"}
        )
        await websocket.close(code=1002)
        return None
    # Milestone AK — a device that does its own wake-word detection. Only
    # meaningful with a mic; ignored otherwise (nothing to detect).
    local_wakeword = hello.get("wakeword") == "local" and "mic" in capabilities
    return DeviceConnection(websocket, capabilities, local_wakeword=local_wakeword)


async def _handle_audio(conn: DeviceConnection, chunk: bytes, session_id: str) -> bool:
    """Feed one PCM frame to the wake-word machine. Returns False when the
    connection should end (binary from a device that never declared a mic)."""
    if not conn.has("mic"):
        await conn.send_json({"type": "error", "message": "binary audio requires the mic capability"})
        await conn.ws.close(code=1002)
        return False
    samples = np.frombuffer(chunk, dtype=np.int16)
    if len(samples) == 0:
        return True
    settings = get_settings()
    if conn.busy:
        # A chat is in flight (minutes on local CPU) — keep draining the
        # socket but never queue stale audio behind it. Exception (Milestone K
        # barge-in): while a reply is audibly playing, frames feed the
        # wake-word model so "hey jarvis" can interrupt. A local-wakeword device
        # (Milestone AK) doesn't stream during playback and barges in with a
        # {"type": "wake"} message instead, so its frames are never scored here.
        if (
            not conn.local_wakeword
            and conn.speaking
            and settings.bargein_enabled
            and voice.predict_wakeword(samples) > settings.bargein_threshold
        ):
            await _barge_in(conn, session_id)
        return True

    if conn.mode == "followup":
        # Milestone X — a spoken reply just finished; for a short window a
        # voiced frame starts command capture directly, no wake word needed.
        rms = float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))
        if rms >= settings.silence_rms_threshold:
            conn.mode = "awake"  # speech began — capture it, this frame included
            conn.command_buffer = bytearray(chunk)
            conn.silence_frames = 0
            conn.command_frames = 1
            await conn.send_json({"type": "state", "value": "awake"})
            return True
        conn.followup_frames -= 1
        if conn.followup_frames <= 0:
            conn.mode = "listening"  # silent window — back to wake-word listening
            _kick_announcements(conn)  # Milestone AJ — window closed, connection idle
        return True

    if conn.mode == "listening":
        if conn.local_wakeword:
            # Milestone AK — the device only streams after its own wake
            # detection, so this first frame is already the start of the
            # command (this frame included). No server-side wake model runs.
            conn.mode = "awake"
            conn.command_buffer = bytearray(chunk)
            conn.silence_frames = 0
            conn.command_frames = 1
            await conn.send_json({"type": "state", "value": "awake"})
            return True
        if voice.predict_wakeword(samples) > settings.wakeword_threshold:
            conn.mode = "awake"
            conn.command_buffer = bytearray()
            conn.silence_frames = 0
            conn.command_frames = 0
            await conn.send_json({"type": "state", "value": "awake"})
        return True

    conn.command_buffer += chunk
    conn.command_frames += 1
    rms = float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))
    conn.silence_frames = conn.silence_frames + 1 if rms < settings.silence_rms_threshold else 0

    if conn.silence_frames >= settings.silence_frames_to_stop or conn.command_frames >= settings.max_command_frames:
        conn.busy = True
        conn.mode = "listening"
        pcm = bytes(conn.command_buffer)
        conn.command_buffer = bytearray()
        await conn.send_json({"type": "state", "value": "processing"})
        conn.task = asyncio.create_task(_process_command(conn, pcm, session_id))
    return True


async def _handle_json(conn: DeviceConnection, raw: str, session_id: str) -> None:
    try:
        message = json.loads(raw)
    except json.JSONDecodeError:
        await conn.send_json({"type": "error", "message": "malformed JSON"})
        return
    kind = message.get("type") if isinstance(message, dict) else None

    if kind == "text":
        text = (message.get("text") or "").strip()
        if not text:
            await conn.send_json({"type": "error", "message": "text message is empty"})
            return
        if conn.busy:
            await conn.send_json({"type": "error", "message": "busy — a chat is already in progress"})
            return
        conn.busy = True
        conn.task = asyncio.create_task(_guarded_chat(conn, text, session_id))
        return

    if kind == "approval_response":
        if not conn.has("display") or message.get("id") != conn.pending_approval_id:
            await conn.send_json({"type": "error", "message": "no matching approval is pending"})
            return
        conn.pending_approval_id = None
        conn.task = asyncio.create_task(
            _resume_approval(conn, message["id"], bool(message.get("approved")))
        )
        return

    if kind == "playback_done":
        if not conn.awaiting_playback:
            await conn.send_json({"type": "error", "message": "no playback is awaiting"})
            return
        conn.awaiting_playback = False
        conn.speaking = False
        if not conn.local_wakeword:
            voice.reset_wakeword()  # wipe streaming state before server listening resumes
        # Milestone X — the reply was fully played (half-duplex held): open the
        # follow-up window instead of dropping straight to wake-word listening.
        # Skipped for local-wakeword devices (Milestone AK): they aren't
        # streaming after playback, so there's nothing for the window to catch —
        # go straight back to idle (local wake detection resumes on the device).
        settings = get_settings()
        if settings.followup_window_seconds > 0 and conn.has("mic") and not conn.local_wakeword:
            await _enter_followup(conn, settings)
        else:
            await _set_idle(conn)
        return

    if kind == "wake":
        # Milestone AK — a local-wakeword device detected the wake phrase. While
        # a reply is audibly playing this is a barge-in (mirrors K's semantics);
        # otherwise it's a stray signal (the initial command arrives as frames,
        # not a wake message) and is ignored.
        if not conn.local_wakeword:
            await conn.send_json(
                {"type": "error", "message": "wake requires a local-wakeword device"}
            )
            return
        if conn.busy and conn.speaking and get_settings().bargein_enabled:
            await _barge_in(conn, session_id)
        return

    await conn.send_json({"type": "error", "message": f"unknown message type: {kind}"})


async def _process_command(conn: DeviceConnection, pcm: bytes, session_id: str) -> None:
    try:
        text = (await voice.transcribe_pcm(pcm)).strip()
        if not conn.local_wakeword:
            voice.reset_wakeword()  # a local-wakeword device never touches the shared model
        if not text:
            # False wake trigger on background noise — same guard as the old
            # /voice/listen: silently go back to listening.
            await _set_idle(conn)
            return
        await _run_chat_streaming(conn, text, session_id)
    except asyncio.CancelledError:
        raise  # barge-in — _barge_in already restored the connection state
    except Exception as e:
        await _fail(conn, e)


async def _guarded_chat(conn: DeviceConnection, text: str, session_id: str) -> None:
    try:
        await _run_chat(conn, text, session_id)
    except Exception as e:
        await _fail(conn, e)


async def _resume_approval(conn: DeviceConnection, approval_id: str, approved: bool) -> None:
    try:
        result = await agent.resolve_approval(approval_id, approved)
        await _deliver(conn, result)
    except Exception as e:
        # Includes ValueError for an unknown/expired approval id (e.g. it was
        # already resolved via POST /chat/approve).
        await _fail(conn, e)


async def _run_chat(conn: DeviceConnection, text: str, session_id: str) -> None:
    conn.interrupted = False
    if conn.has("display"):
        await conn.send_json({"type": "display", "role": "user", "text": text})
    result = await agent.chat(text, session_id, remote=conn.remote, origin="device")
    await _deliver(conn, result)


async def _run_chat_streaming(conn: DeviceConnection, text: str, session_id: str) -> None:
    """Milestone K — the voice path streams the reply: tokens are chunked into
    sentences and each is synthesized and sent as its own "speak" message while
    the rest is still generating, so first audio starts after the first sentence
    instead of the whole reply. Approvals degrade to the non-streaming _deliver
    path (the continuation arrives as one ChatResult)."""
    conn.interrupted = False
    conn.spoken = []
    conn.stream_saved = False
    if conn.has("display"):
        await conn.send_json({"type": "display", "role": "user", "text": text})

    buffer = ""
    full_text = ""
    tools_used: list[str] = []
    images: list[str] = []
    # Milestone AU — stream_chat holds the turn lock while suspended, so this
    # consumer must aclose() it whenever it stops early (approval returns,
    # barge-in cancellation), and the speaker-only auto-approval must run AFTER the
    # stream is closed — resolve_approval re-acquires the lock, and calling it
    # while the generator still held it would deadlock.
    approval_id: str | None = None
    stream = agent.stream_chat(text, session_id, remote=conn.remote, origin="device")
    try:
        async for event in stream:
            kind = event["type"]
            if kind == "token":
                buffer += event["text"]
                full_text += event["text"]
                sentences, buffer = voice.pop_sentences(buffer)
                for sentence in sentences:
                    await _send_speak(conn, sentence)
            elif kind == "approval":
                conn.stream_saved = True  # whatever follows is saved by resolve_approval
                if conn.has("display"):
                    conn.pending_approval_id = event["id"]
                    await conn.send_json(
                        {"type": "approval", "id": event["id"], "description": event["description"]}
                    )
                    return  # busy stays True until approval_response
                # A speaker-only device cannot present a meaningful approval
                # prompt. Never turn that absence into implicit consent: close
                # the stream before resolving (the resolver takes the same
                # turn lock) and deny the pending action below.
                approval_id = event["id"]
                approval_description = event["description"]
                break
            elif kind == "done":
                conn.stream_saved = True
                tools_used = event["tools_used"]
                images = event["images"]
            elif kind == "error":
                conn.stream_saved = True  # the fallback message was saved — speak it too
                buffer += " " + event["message"]
                full_text += " " + event["message"]
    finally:
        await stream.aclose()

    if approval_id is not None:
        result = await agent.resolve_approval(approval_id, approved=False)
        await _deliver(conn, result, denied=[approval_description])
        return

    full_text = full_text.strip()
    # display before the seconds-long synthesis of the tail so text lands now
    if conn.has("display") and full_text:
        await conn.send_json(
            {
                "type": "display",
                "role": "jarvis",
                "text": full_text,
                "tools_used": tools_used,
                "images": images,
            }
        )
    sentences, rest = voice.pop_sentences(buffer)
    for sentence in sentences:
        await _send_speak(conn, sentence)
    if rest.strip():
        await _send_speak(conn, rest.strip())
    if conn.speaking:
        # Stay busy until the device has played everything and reports
        # playback_done. The flag must be set before speak_done goes out, or a
        # fast device's playback_done could race the reader loop.
        _await_playback(conn)
        await conn.send_json({"type": "speak_done"})
        return
    await _set_idle(conn)


async def _send_speak(conn: DeviceConnection, text: str) -> None:
    """Synthesize and send one sentence chunk (no-op without a speaker)."""
    if not conn.has("speaker"):
        return
    wav = await voice.synthesize(text)
    if conn.interrupted:
        raise asyncio.CancelledError  # barge-in landed while synthesizing
    conn.speaking = True
    conn.spoken.append(text)
    await conn.send_json({"type": "speak", "audio_b64": base64.b64encode(wav).decode("ascii")})


async def _barge_in(conn: DeviceConnection, session_id: str) -> None:
    """Milestone K — the wake phrase was said while a reply was playing: stop
    the device's audio, abandon the rest of the delivery, and go straight to
    command capture (the wake phrase itself was the barge-in)."""
    conn.interrupted = True
    await conn.send_json({"type": "stop_playback"})
    if conn.task is not None and not conn.task.done():
        conn.task.cancel()
        if conn.spoken and not conn.stream_saved:
            # The stream was cancelled before the agent saved the reply — keep
            # history coherent with what the user actually heard.
            await memory.save_message(
                session_id, "assistant", " ".join(conn.spoken) + " [interrupted]"
            )
    conn.busy = False
    conn.awaiting_playback = False
    conn.speaking = False
    conn.pending_approval_id = None
    if not conn.local_wakeword:
        voice.reset_wakeword()
    conn.mode = "awake"
    conn.command_buffer = bytearray()
    conn.silence_frames = 0
    conn.command_frames = 0
    await conn.send_json({"type": "state", "value": "awake"})


async def _deliver(conn: DeviceConnection, result: agent.ChatResult,
                   denied: list[str] | None = None) -> None:
    if conn.has("display") and result.approval is not None:
        conn.pending_approval_id = result.approval.id
        await conn.send_json(
            {"type": "approval", "id": result.approval.id, "description": result.approval.description}
        )
        return  # busy stays True (frames keep dropping) until approval_response

    denied = list(denied or [])
    while result.approval is not None:
        # A device with no display cannot ask the owner to approve a mutation.
        # Treat that as a denial, rather than granting the tool by default.
        denied.append(result.approval.description)
        result = await agent.resolve_approval(result.approval.id, approved=False)
    reply = result.reply or ""
    if denied:
        reply = (
            "That required approval I can't request on this device: "
            + "; ".join(denied) + ". " + reply
        ).strip()

    # display before the seconds-long synthesize so text appears immediately
    if conn.has("display") and reply:
        await conn.send_json(
            {
                "type": "display",
                "role": "jarvis",
                "text": reply,
                "tools_used": result.tools_used,
                "images": result.images,
            }
        )
    if conn.has("speaker") and reply:
        # Chunked like the streaming path (first audio sooner) and ends with
        # the same speak_done, so clients handle one delivery shape.
        sentences, rest = voice.pop_sentences(reply)
        for sentence in sentences:
            await _send_speak(conn, sentence)
        if rest.strip():
            await _send_speak(conn, rest.strip())
    if conn.speaking:
        _await_playback(conn)
        await conn.send_json({"type": "speak_done"})
        return
    await _set_idle(conn)


def _announcement_text(event: dict) -> str:
    """Render a deliverable event as a spoken line. Unknown types return ""
    (skipped) — same shape as telegram._format_event."""
    kind = event.get("type")
    if kind == "reminder":
        return f"Reminder: {event.get('message', '')}"
    if kind == "briefing":
        return event.get("content", "")
    if kind == "task_result":
        return f"Task finished: {event.get('goal', '')}. {event.get('content', '')}"
    if kind == "timer_done":
        return event.get("message", "Timer done")
    return ""


class _Announcer:
    """Milestone AJ — duck-types the events.publish subscriber interface (like
    telegram's _EventForwarder): converts deliverable events into queued spoken
    announcements on one speaker connection."""

    def __init__(self, conn: DeviceConnection):
        self.conn = conn

    async def send_json(self, event: dict) -> None:
        text = _announcement_text(event)
        if not text:
            return
        self.conn.announce_queue.append(text)
        _kick_announcements(self.conn)


def _kick_announcements(conn: DeviceConnection) -> None:
    """Start playing queued announcements if the connection is truly idle —
    never over a chat, a playing reply, command capture, or a follow-up
    window (half-duplex; the queue drains on the next _set_idle otherwise)."""
    if not conn.announce_queue or conn.busy or conn.mode != "listening":
        return
    conn.busy = True
    conn.task = asyncio.create_task(_play_announcement(conn))


async def _play_announcement(conn: DeviceConnection) -> None:
    """Speak one queued announcement through the normal speak/playback cycle;
    the playback_done → _set_idle path drains the rest one at a time."""
    try:
        text = conn.announce_queue.pop(0)
        conn.interrupted = False
        conn.spoken = []
        conn.stream_saved = True  # not a chat reply — nothing to save on barge-in
        sentences, rest = voice.pop_sentences(text)
        for sentence in sentences:
            await _send_speak(conn, sentence)
        if rest.strip():
            await _send_speak(conn, rest.strip())
        if conn.speaking:
            _await_playback(conn)
            await conn.send_json({"type": "speak_done"})
            return
        await _set_idle(conn)
    except asyncio.CancelledError:
        raise  # barge-in — _barge_in already restored the connection state
    except Exception as e:
        await _fail(conn, e)


def _await_playback(conn: DeviceConnection) -> None:
    """Hold the connection busy until playback_done, with a timeout safety net."""
    conn.awaiting_playback = True
    conn.playback_epoch += 1
    epoch = conn.playback_epoch
    conn.playback_guard = asyncio.create_task(_playback_timeout(conn, epoch))


async def _playback_timeout(conn: DeviceConnection, epoch: int) -> None:
    await asyncio.sleep(_PLAYBACK_TIMEOUT_SECONDS)
    # Only fire if this exact playback is still outstanding — a newer playback
    # (or a real playback_done) bumps the epoch / clears the flag first.
    if conn.awaiting_playback and conn.playback_epoch == epoch:
        conn.awaiting_playback = False
        await _set_idle(conn)


async def _enter_followup(conn: DeviceConnection, settings) -> None:
    """Milestone X — same reset as _set_idle, but the machine parks in
    "followup" for followup_window_seconds' worth of frames (12.5/s at the
    16kHz/1280-sample contract). On the wire it's still "listening" — the
    window is a server-internal sub-state, no client changes needed."""
    conn.busy = False
    conn.awaiting_playback = False
    conn.speaking = False
    conn.pending_approval_id = None
    conn.mode = "followup"
    conn.followup_frames = max(
        1, int(settings.followup_window_seconds * voice.SAMPLE_RATE / voice.FRAME_SAMPLES)
    )
    conn.command_buffer = bytearray()
    conn.silence_frames = 0
    conn.command_frames = 0
    try:
        await conn.send_json({"type": "state", "value": "listening"})
    except Exception:
        pass  # device went away mid-chat — nothing left to tell it


async def _set_idle(conn: DeviceConnection) -> None:
    conn.busy = False
    conn.awaiting_playback = False
    conn.speaking = False
    conn.pending_approval_id = None
    conn.mode = "listening"
    conn.command_buffer = bytearray()
    conn.silence_frames = 0
    conn.command_frames = 0
    if conn.has("mic"):
        try:
            await conn.send_json({"type": "state", "value": "listening"})
        except Exception:
            pass  # device went away mid-chat — nothing left to tell it
    _kick_announcements(conn)  # Milestone AJ — idle is when queued announcements play


async def _fail(conn: DeviceConnection, exc: Exception) -> None:
    try:
        await conn.send_json({"type": "error", "message": llm.friendly_error(exc)})
    except Exception:
        pass
    await _set_idle(conn)
