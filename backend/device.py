"""Milestone B — the /device WebSocket protocol handler.

Any hardware that can stream mic audio and play/render what it's told is a
full Jarvis: the backend owns the whole hands-free loop (audio in → wake word
→ STT → chat → speak out), which used to live client-side in page.tsx.

Wire protocol — all JSON messages are single text frames; the ONLY binary
frames are inbound mic audio (16kHz mono int16 PCM, 1280-sample/80ms chunks,
same as the old /voice/listen):

  inbound:  {"type": "hello", "capabilities": ["mic","speaker","display","camera"]}
                — required first message
            binary PCM frame (requires the mic capability)
            {"type": "text", "text": ...} — typed input for dumb devices
            {"type": "approval_response", "id": ..., "approved": bool}
            {"type": "playback_done"} — a speaker device reports it finished
                playing the last "speak" audio. The server holds the connection
                busy (dropping mic frames) from when it sends "speak" until this
                arrives, so the device's own TTS can't retrigger the wake word
                (the half-duplex echo gate — Milestone F).
            (image_frame and button are reserved for later milestones — until
            then they fall through to the unknown-type error like anything else)

  outbound: {"type": "state", "value": "listening"|"awake"|"processing"} — mic devices
            {"type": "display", "role": "user"|"jarvis", "text", "tools_used", "images"}
            {"type": "speak", "audio_b64": <base64 WAV>} — speaker devices
            {"type": "approval", "id", "description"} — display devices
            {"type": "reminder"|"briefing"|"task_result", ...} — events.py
                deliverables passed through unchanged (display devices only:
                get_due_* marks rows delivered on publish, and a device that
                can't render them would silently eat them)
            {"type": "error", "message": ...}
"""

import asyncio
import base64
import json

import numpy as np

import agent
import events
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

    def __init__(self, websocket, capabilities: set[str], remote: bool = False):
        self.ws = websocket
        self.capabilities = capabilities
        self.remote = remote  # handshake came through the public tunnel (Milestone J)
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
        # wake-word machine (lifted from the old /voice/listen endpoint).
        # voice.predict_wakeword wraps ONE process-global openwakeword model
        # with internal streaming state — two simultaneously-streaming mic
        # devices would corrupt each other's detection. Accepted: single user,
        # one physical mic in practice.
        self.mode = "listening"  # "listening" | "awake"
        self.command_buffer = bytearray()
        self.silence_frames = 0
        self.command_frames = 0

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
    if conn.has("display"):
        events.subscribe(conn)
        events.notify()  # flush any backlog that accumulated while nobody was connected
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
        events.unsubscribe(conn)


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
    return DeviceConnection(websocket, capabilities)


async def _handle_audio(conn: DeviceConnection, chunk: bytes, session_id: str) -> bool:
    """Feed one PCM frame to the wake-word machine. Returns False when the
    connection should end (binary from a device that never declared a mic)."""
    if not conn.has("mic"):
        await conn.send_json({"type": "error", "message": "binary audio requires the mic capability"})
        await conn.ws.close(code=1002)
        return False
    if conn.busy:
        # A chat is in flight (minutes on local CPU) — keep draining the
        # socket but never queue stale audio behind it.
        return True
    samples = np.frombuffer(chunk, dtype=np.int16)
    if len(samples) == 0:
        return True
    settings = get_settings()

    if conn.mode == "listening":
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
        voice.reset_wakeword()  # wipe any streaming state before listening resumes
        await _set_idle(conn)
        return

    await conn.send_json({"type": "error", "message": f"unknown message type: {kind}"})


async def _process_command(conn: DeviceConnection, pcm: bytes, session_id: str) -> None:
    try:
        text = (await voice.transcribe_pcm(pcm)).strip()
        voice.reset_wakeword()
        if not text:
            # False wake trigger on background noise — same guard as the old
            # /voice/listen: silently go back to listening.
            await _set_idle(conn)
            return
        await _run_chat(conn, text, session_id)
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
    if conn.has("display"):
        await conn.send_json({"type": "display", "role": "user", "text": text})
    result = await agent.chat(text, session_id, remote=conn.remote, origin="device")
    await _deliver(conn, result)


async def _deliver(conn: DeviceConnection, result: agent.ChatResult) -> None:
    if conn.has("display") and result.approval is not None:
        conn.pending_approval_id = result.approval.id
        await conn.send_json(
            {"type": "approval", "id": result.approval.id, "description": result.approval.description}
        )
        return  # busy stays True (frames keep dropping) until approval_response

    denied: list[str] = []
    while result.approval is not None:
        # No display to ask on — deny and continue, same as the briefing loop.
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
        wav = await voice.synthesize(reply)
        await conn.send_json({"type": "speak", "audio_b64": base64.b64encode(wav).decode("ascii")})
        # Stay busy (mic frames keep dropping) until the device finishes playing
        # this audio and reports playback_done — the half-duplex echo gate.
        _await_playback(conn)
        return
    await _set_idle(conn)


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


async def _set_idle(conn: DeviceConnection) -> None:
    conn.busy = False
    conn.awaiting_playback = False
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


async def _fail(conn: DeviceConnection, exc: Exception) -> None:
    try:
        await conn.send_json({"type": "error", "message": str(exc)})
    except Exception:
        pass
    await _set_idle(conn)
