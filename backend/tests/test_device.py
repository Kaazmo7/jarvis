import asyncio
import base64
import time
from contextlib import contextmanager
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import agent
import device
import events
import main
import memory
import voice
from auth import create_access_token
from config import get_settings
from tests.conftest import make_text_response, make_tool_call_response


@pytest.fixture(autouse=True)
def clear_subscribers():
    events._subscribers.clear()
    events._wake.clear()
    yield
    events._subscribers.clear()
    events._wake.clear()


def _token() -> str:
    # Same real-.env caveat as test_main.py — see the NOTE there.
    return create_access_token(get_settings())


@contextmanager
def _device(client, capabilities):
    """Connect to /device and complete the hello handshake."""
    with client.websocket_connect(f"/device?token={_token()}") as ws:
        ws.send_json({"type": "hello", "capabilities": capabilities})
        yield ws


def _receive_type(ws, expected):
    """AY may precede a legacy deliverable with its persisted inbox event."""
    while True:
        event = ws.receive_json()
        if event["type"] == expected:
            return event


# Deliberately untested: the "text while busy" error path. Controlling
# in-flight chat timing through TestClient's portal thread is fragile; the
# guard is two lines and the frame-drop design exercises the same busy flag.


def test_device_rejects_missing_token():
    with TestClient(main.app) as client:
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect("/device"):
                pass
    assert exc.value.code == 1008


def test_device_rejects_invalid_token():
    with TestClient(main.app) as client:
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect("/device?token=garbage"):
                pass
    assert exc.value.code == 1008


def test_device_rejects_non_hello_first_message():
    with TestClient(main.app) as client:
        with client.websocket_connect(f"/device?token={_token()}") as ws:
            ws.send_json({"type": "text", "text": "hi"})
            assert ws.receive_json()["type"] == "error"
            with pytest.raises(WebSocketDisconnect) as exc:
                ws.receive_json()
            assert exc.value.code == 1002


def test_device_rejects_unknown_capability():
    with TestClient(main.app) as client:
        with client.websocket_connect(f"/device?token={_token()}") as ws:
            ws.send_json({"type": "hello", "capabilities": ["mic", "teleport"]})
            assert ws.receive_json()["type"] == "error"
            with pytest.raises(WebSocketDisconnect) as exc:
                ws.receive_json()
            assert exc.value.code == 1002


def test_device_delivers_briefing_backlog_once():
    with TestClient(main.app) as client:
        asyncio.run(memory.create_briefing("Good morning, sir."))
        with _device(client, ["display"]) as ws:
            event = _receive_type(ws, "briefing")
    assert event["type"] == "briefing"
    assert event["content"] == "Good morning, sir."
    assert asyncio.run(memory.get_due_briefings()) == []


def test_device_delivers_due_reminder():
    past = (datetime.now() - timedelta(minutes=1)).isoformat()
    with TestClient(main.app) as client:
        asyncio.run(memory.create_reminder("Stand up, sir.", past))
        with _device(client, ["display"]) as ws:
            event = _receive_type(ws, "reminder")
    assert event["type"] == "reminder"
    assert event["message"] == "Stand up, sir."
    assert asyncio.run(memory.get_due_reminders()) == []


def test_device_delivers_task_result():
    with TestClient(main.app) as client:
        asyncio.run(memory.create_task_result("research arc reactors", "Done. Three designs found."))
        with _device(client, ["display"]) as ws:
            event = _receive_type(ws, "task_result")
    assert event["type"] == "task_result"
    assert event["goal"] == "research arc reactors"
    assert asyncio.run(memory.get_due_task_results()) == []


def test_device_without_display_not_subscribed_to_events():
    with TestClient(main.app) as client:
        with _device(client, ["speaker"]) as ws:
            # Round-trip an unknown message as a sync point proving the hello
            # was fully processed before we inspect the subscriber set.
            ws.send_json({"type": "nonsense"})
            assert ws.receive_json()["type"] == "error"
            assert not events.has_subscribers()


# --- Milestone AJ — spoken announcements ----------------------------------------


def _enable_announce(isolated_db, monkeypatch):
    isolated_db.announce_enabled = True
    monkeypatch.setattr(device, "get_settings", lambda: isolated_db)

    async def fake_synthesize(text):
        return b"RIFFfake"

    monkeypatch.setattr(voice, "synthesize", fake_synthesize)


def test_device_speaker_announces_due_reminder(monkeypatch, isolated_db):
    _enable_announce(isolated_db, monkeypatch)
    past = (datetime.now() - timedelta(minutes=1)).isoformat()
    with TestClient(main.app) as client:
        asyncio.run(memory.create_reminder("Stand up, sir.", past))
        with _device(client, ["speaker"]) as ws:
            first = ws.receive_json()
            assert first["type"] == "speak"
            while True:
                msg = ws.receive_json()
                if msg["type"] == "speak_done":
                    break
                assert msg["type"] == "speak"
            ws.send_json({"type": "playback_done"})
            # Sync point: the error round-trip proves playback_done was processed.
            ws.send_json({"type": "nonsense"})
            assert ws.receive_json()["type"] == "error"
    assert asyncio.run(memory.get_due_reminders()) == []


def test_announcement_queues_while_busy_and_drains_on_idle(monkeypatch, isolated_db):
    _enable_announce(isolated_db, monkeypatch)
    sent: list[dict] = []

    class FakeWS:
        async def send_json(self, payload):
            sent.append(payload)

    async def scenario():
        conn = device.DeviceConnection(FakeWS(), {"speaker"})
        announcer = device._Announcer(conn)
        conn.busy = True  # an exchange is in flight
        await announcer.send_json({"type": "reminder", "message": "Tea time"})
        assert conn.announce_queue == ["Reminder: Tea time"]
        assert sent == []  # never interrupts

        await device._set_idle(conn)  # exchange over — queue drains
        await conn.task
        assert conn.announce_queue == []
        if conn.playback_guard is not None:
            conn.playback_guard.cancel()

    asyncio.run(scenario())
    kinds = [m["type"] for m in sent]
    assert "speak" in kinds
    assert kinds[-1] == "speak_done"


def test_announcement_text_shapes():
    assert device._announcement_text({"type": "timer_done", "message": "Timer done: tea"}) == "Timer done: tea"
    assert device._announcement_text({"type": "reminder", "message": "x"}) == "Reminder: x"
    assert device._announcement_text({"type": "unknown_thing"}) == ""


def test_device_text_chat_displays_reply(fake_acompletion):
    fake_acompletion.responses.append(make_text_response("Hello, sir."))
    with TestClient(main.app) as client:
        with _device(client, ["display"]) as ws:
            ws.send_json({"type": "text", "text": "hi jarvis"})
            assert ws.receive_json() == {"type": "display", "role": "user", "text": "hi jarvis"}
            reply = ws.receive_json()
    assert reply["type"] == "display"
    assert reply["role"] == "jarvis"
    assert reply["text"] == "Hello, sir."
    assert reply["tools_used"] == []


def test_device_text_chat_speaks_when_speaker(fake_acompletion, monkeypatch):
    fake_acompletion.responses.append(make_text_response("Hello, sir."))

    async def fake_synthesize(text):
        return b"FAKEWAV"

    monkeypatch.setattr(voice, "synthesize", fake_synthesize)
    with TestClient(main.app) as client:
        with _device(client, ["display", "speaker"]) as ws:
            ws.send_json({"type": "text", "text": "hi jarvis"})
            ws.receive_json()  # display user echo
            ws.receive_json()  # display jarvis reply
            speak = ws.receive_json()
            # Milestone K: replies arrive as speak chunk(s) closed by speak_done.
            assert ws.receive_json() == {"type": "speak_done"}
            ws.send_json({"type": "playback_done"})  # release the echo gate
    assert speak["type"] == "speak"
    assert speak["audio_b64"] == base64.b64encode(b"FAKEWAV").decode("ascii")


def test_device_approval_roundtrip(fake_acompletion, monkeypatch):
    fake_acompletion.responses.append(
        make_tool_call_response("run_shell", {"command": "echo hi"})
    )

    async def fake_run_tool(name, args):
        assert name == "run_shell"
        return "hi"

    monkeypatch.setattr(agent, "_run_tool", fake_run_tool)

    with TestClient(main.app) as client:
        with _device(client, ["display"]) as ws:
            ws.send_json({"type": "text", "text": "run echo hi"})
            assert ws.receive_json()["role"] == "user"
            approval = ws.receive_json()
            assert approval["type"] == "approval"
            assert "echo hi" in approval["description"]

            fake_acompletion.responses.append(make_text_response("Done, sir."))
            ws.send_json({"type": "approval_response", "id": approval["id"], "approved": True})
            reply = ws.receive_json()
    assert reply["type"] == "display"
    assert reply["text"] == "Done, sir."
    assert reply["tools_used"] == ["run_shell"]


def test_device_disconnect_drops_pending_approval(fake_acompletion):
    # Milestone S — a device that disconnects with an unanswered approval must
    # not leak its _PENDING entry (which holds the connection's _ChatState).
    fake_acompletion.responses.append(
        make_tool_call_response("run_shell", {"command": "echo hi"})
    )
    with TestClient(main.app) as client:
        with _device(client, ["display"]) as ws:
            ws.send_json({"type": "text", "text": "run echo hi"})
            assert ws.receive_json()["role"] == "user"
            approval = ws.receive_json()
            assert approval["type"] == "approval"
            assert len(agent._PENDING) == 1  # pending exists while connected
        # Socket closed without an approval_response — handle()'s finally runs on
        # the portal thread, so poll briefly for the cleanup to land.
        for _ in range(40):
            if not agent._PENDING:
                break
            time.sleep(0.05)
    assert agent._PENDING == {}


def test_device_approval_auto_denied_without_display(fake_acompletion, monkeypatch):
    fake_acompletion.responses.append(
        make_tool_call_response("run_shell", {"command": "echo hi"})
    )
    fake_acompletion.responses.append(make_text_response("Understood, sir."))

    tool_calls = []

    async def fake_run_tool(name, args):
        tool_calls.append(name)
        return "should never run"

    monkeypatch.setattr(agent, "_run_tool", fake_run_tool)

    spoken = []

    async def fake_synthesize(text):
        spoken.append(text)
        return b"FAKEWAV"

    monkeypatch.setattr(voice, "synthesize", fake_synthesize)

    with TestClient(main.app) as client:
        with _device(client, ["speaker"]) as ws:
            ws.send_json({"type": "text", "text": "run echo hi"})
            # No display — the speak chunks are the first messages (Milestone K:
            # the folded reply may split into several sentence chunks).
            speaks = []
            while True:
                msg = ws.receive_json()
                if msg["type"] == "speak_done":
                    break
                assert msg["type"] == "speak"
                speaks.append(msg)
            ws.send_json({"type": "playback_done"})  # release the echo gate
    assert speaks
    assert tool_calls == []
    # The approval description is folded into the spoken reply.
    assert "echo hi" in " ".join(spoken)
    assert "Understood, sir." in " ".join(spoken)


def test_device_wakeword_flow(fake_acompletion, monkeypatch):
    monkeypatch.setattr(voice, "predict_wakeword", lambda samples: 1.0)
    monkeypatch.setattr(voice, "reset_wakeword", lambda: None)

    async def fake_transcribe_pcm(pcm):
        return "hello there"

    async def fake_synthesize(text):
        return b"FAKEWAV"

    monkeypatch.setattr(voice, "transcribe_pcm", fake_transcribe_pcm)
    monkeypatch.setattr(voice, "synthesize", fake_synthesize)
    fake_acompletion.responses.append(make_text_response("Good evening, sir."))

    frame = b"\x00" * 2560  # 1280 int16 zero samples: RMS 0 < silence threshold
    with TestClient(main.app) as client:
        with _device(client, ["mic", "speaker", "display"]) as ws:
            assert ws.receive_json() == {"type": "state", "value": "listening"}
            ws.send_bytes(frame)
            assert ws.receive_json() == {"type": "state", "value": "awake"}
            for _ in range(get_settings().silence_frames_to_stop):
                ws.send_bytes(frame)
            assert ws.receive_json() == {"type": "state", "value": "processing"}
            assert ws.receive_json() == {"type": "display", "role": "user", "text": "hello there"}
            reply = ws.receive_json()
            assert reply["type"] == "display" and reply["text"] == "Good evening, sir."
            assert ws.receive_json()["type"] == "speak"
            assert ws.receive_json() == {"type": "speak_done"}
            # Server now holds busy through playback — it only returns to
            # listening once the device reports it finished playing (Milestone F).
            ws.send_json({"type": "playback_done"})
            assert ws.receive_json() == {"type": "state", "value": "listening"}


def test_device_bargein_interrupts_playback(monkeypatch):
    """Milestone K — the wake phrase mid-reply stops playback, saves the
    partial reply with [interrupted], and goes straight to command capture."""
    monkeypatch.setattr(voice, "predict_wakeword", lambda samples: 1.0)
    monkeypatch.setattr(voice, "reset_wakeword", lambda: None)

    async def fake_transcribe_pcm(pcm):
        return "tell me a story"

    async def fake_synthesize(text):
        return b"FAKEWAV"

    monkeypatch.setattr(voice, "transcribe_pcm", fake_transcribe_pcm)
    monkeypatch.setattr(voice, "synthesize", fake_synthesize)

    async def fake_stream_chat(text, session_id, **kwargs):
        # First sentence pops and is spoken; then the stream parks mid-flight
        # so the barge-in lands while the reply is still "generating".
        yield {"type": "token", "text": "Once upon a time there was a very old server. "}
        await asyncio.Event().wait()  # parked until the barge-in cancels the task

    monkeypatch.setattr(agent, "stream_chat", fake_stream_chat)

    frame = b"\x00" * 2560
    with TestClient(main.app) as client:
        with _device(client, ["mic", "speaker", "display"]) as ws:
            assert ws.receive_json() == {"type": "state", "value": "listening"}
            ws.send_bytes(frame)  # wake
            assert ws.receive_json() == {"type": "state", "value": "awake"}
            for _ in range(get_settings().silence_frames_to_stop):
                ws.send_bytes(frame)
            assert ws.receive_json() == {"type": "state", "value": "processing"}
            assert ws.receive_json()["role"] == "user"
            assert ws.receive_json()["type"] == "speak"  # first sentence chunk
            # Jarvis is mid-reply — the wake phrase again (every frame scores
            # 1.0 here) interrupts instead of being dropped.
            ws.send_bytes(frame)
            assert ws.receive_json() == {"type": "stop_playback"}
            assert ws.receive_json() == {"type": "state", "value": "awake"}
    history = asyncio.run(memory.get_history(main.DEFAULT_SESSION_ID))
    interrupted = [
        m for m in history
        if m["role"] == "assistant" and m["content"].endswith("[interrupted]")
    ]
    assert interrupted
    assert "Once upon a time" in interrupted[0]["content"]


# --- Milestone AK — on-satellite (local) wake word -----------------------------


def _no_server_wakeword(monkeypatch):
    """A local-wakeword device must never touch the process-global wake model —
    neither predict nor reset. Wire both to raise so any stray call fails loud."""
    def _predict(samples):
        raise AssertionError("server predict_wakeword ran for a local-wakeword device")

    def _reset():
        raise AssertionError("server reset_wakeword ran for a local-wakeword device")

    monkeypatch.setattr(voice, "predict_wakeword", _predict)
    monkeypatch.setattr(voice, "reset_wakeword", _reset)


def test_local_wakeword_captures_command_without_server_wakeword(fake_acompletion, monkeypatch):
    """A local-wakeword device streams only after its own detection, so the
    first frame IS the command — the server must NOT run its wake model."""
    _no_server_wakeword(monkeypatch)

    async def fake_transcribe_pcm(pcm):
        return "what time is it"

    async def fake_synthesize(text):
        return b"FAKEWAV"

    monkeypatch.setattr(voice, "transcribe_pcm", fake_transcribe_pcm)
    monkeypatch.setattr(voice, "synthesize", fake_synthesize)
    fake_acompletion.responses.append(make_text_response("It's late, sir."))

    frame = b"\x00" * 2560
    with TestClient(main.app) as client:
        with client.websocket_connect(f"/device?token={_token()}") as ws:
            ws.send_json(
                {"type": "hello", "capabilities": ["mic", "speaker", "display"], "wakeword": "local"}
            )
            assert ws.receive_json() == {"type": "state", "value": "listening"}
            # First streamed frame starts capture directly — no wake word needed.
            ws.send_bytes(frame)
            assert ws.receive_json() == {"type": "state", "value": "awake"}
            for _ in range(get_settings().silence_frames_to_stop):
                ws.send_bytes(frame)
            assert ws.receive_json() == {"type": "state", "value": "processing"}
            assert ws.receive_json() == {"type": "display", "role": "user", "text": "what time is it"}
            reply = ws.receive_json()
            assert reply["type"] == "display" and reply["text"] == "It's late, sir."
            assert ws.receive_json()["type"] == "speak"
            assert ws.receive_json() == {"type": "speak_done"}
            ws.send_json({"type": "playback_done"})
            # No follow-up window for local devices — straight back to listening.
            assert ws.receive_json() == {"type": "state", "value": "listening"}


def test_local_wakeword_wake_message_barges_in(monkeypatch):
    """During a playing reply, a {"type": "wake"} message from a local-wakeword
    device interrupts (the device detected the wake phrase locally)."""
    _no_server_wakeword(monkeypatch)

    async def fake_transcribe_pcm(pcm):
        return "tell me a story"

    async def fake_synthesize(text):
        return b"FAKEWAV"

    monkeypatch.setattr(voice, "transcribe_pcm", fake_transcribe_pcm)
    monkeypatch.setattr(voice, "synthesize", fake_synthesize)

    async def fake_stream_chat(text, session_id, **kwargs):
        yield {"type": "token", "text": "Once upon a time there was a very old server. "}
        await asyncio.Event().wait()  # park until the barge-in cancels the task

    monkeypatch.setattr(agent, "stream_chat", fake_stream_chat)

    frame = b"\x00" * 2560
    with TestClient(main.app) as client:
        with client.websocket_connect(f"/device?token={_token()}") as ws:
            ws.send_json(
                {"type": "hello", "capabilities": ["mic", "speaker", "display"], "wakeword": "local"}
            )
            assert ws.receive_json() == {"type": "state", "value": "listening"}
            ws.send_bytes(frame)  # start command
            assert ws.receive_json() == {"type": "state", "value": "awake"}
            for _ in range(get_settings().silence_frames_to_stop):
                ws.send_bytes(frame)
            assert ws.receive_json() == {"type": "state", "value": "processing"}
            assert ws.receive_json()["role"] == "user"
            assert ws.receive_json()["type"] == "speak"  # first sentence
            # Barge-in via the control message, not a scored audio frame.
            ws.send_json({"type": "wake"})
            assert ws.receive_json() == {"type": "stop_playback"}
            assert ws.receive_json() == {"type": "state", "value": "awake"}
    history = asyncio.run(memory.get_history(main.DEFAULT_SESSION_ID))
    assert any(
        m["role"] == "assistant" and m["content"].endswith("[interrupted]")
        for m in history
    )


def test_wake_message_rejected_for_server_wakeword_device():
    with TestClient(main.app) as client:
        with _device(client, ["mic", "speaker"]) as ws:
            assert ws.receive_json() == {"type": "state", "value": "listening"}
            ws.send_json({"type": "wake"})  # not a local-wakeword device
            assert ws.receive_json()["type"] == "error"


def test_two_local_wakeword_devices_coexist(fake_acompletion, monkeypatch):
    """The single-mic constraint dies: two local-wakeword devices can each run a
    command because neither touches the process-global wake model."""
    _no_server_wakeword(monkeypatch)

    async def fake_transcribe_pcm(pcm):
        return "ping"

    monkeypatch.setattr(voice, "transcribe_pcm", fake_transcribe_pcm)
    fake_acompletion.responses.append(make_text_response("Pong one, sir."))
    fake_acompletion.responses.append(make_text_response("Pong two, sir."))

    frame = b"\x00" * 2560
    with TestClient(main.app) as client:
        with client.websocket_connect(f"/device?token={_token()}") as a, \
             client.websocket_connect(f"/device?token={_token()}") as b:
            for ws in (a, b):
                ws.send_json({"type": "hello", "capabilities": ["mic", "display"], "wakeword": "local"})
                assert ws.receive_json() == {"type": "state", "value": "listening"}
            # Each device runs a full command; neither errors the other out.
            for ws in (a, b):
                ws.send_bytes(frame)
                assert ws.receive_json() == {"type": "state", "value": "awake"}
                for _ in range(get_settings().silence_frames_to_stop):
                    ws.send_bytes(frame)
                assert ws.receive_json() == {"type": "state", "value": "processing"}
                assert ws.receive_json()["role"] == "user"   # display: user echo
                assert ws.receive_json()["role"] == "jarvis"  # display: reply (no speaker)
                assert ws.receive_json() == {"type": "state", "value": "listening"}


def test_device_playback_done_without_pending_errors():
    with TestClient(main.app) as client:
        with _device(client, ["speaker", "display"]) as ws:
            ws.send_json({"type": "playback_done"})
            assert ws.receive_json()["type"] == "error"


def test_device_reserved_type_gets_error():
    with TestClient(main.app) as client:
        with _device(client, ["display"]) as ws:
            ws.send_json({"type": "image_frame"})
            error = ws.receive_json()
    assert error["type"] == "error"
    assert "image_frame" in error["message"]


def test_device_binary_without_mic_capability():
    with TestClient(main.app) as client:
        with _device(client, ["display"]) as ws:
            ws.send_bytes(b"\x00\x00")
            assert ws.receive_json()["type"] == "error"
            with pytest.raises(WebSocketDisconnect) as exc:
                ws.receive_json()
            assert exc.value.code == 1002


# Milestone X — follow-up window. device.py binds get_settings at import, so
# these tests patch device.get_settings to the isolated test settings (with
# the window enabled) — same trick test_telegram.py uses.

_SILENCE = b"\x00" * 2560              # 1280 int16 zeros: RMS 0
_VOICED = b"\xb8\x0b" * 1280           # 1280 int16 samples of 3000: RMS 3000


def _enable_followup(isolated_db, monkeypatch, seconds=2.0):
    isolated_db.followup_window_seconds = seconds
    monkeypatch.setattr(device, "get_settings", lambda: isolated_db)
    return max(1, int(seconds * voice.SAMPLE_RATE / voice.FRAME_SAMPLES))


def test_device_followup_window_captures_second_command(fake_acompletion, monkeypatch, isolated_db):
    _enable_followup(isolated_db, monkeypatch)
    monkeypatch.setattr(voice, "predict_wakeword", lambda samples: 1.0)
    monkeypatch.setattr(voice, "reset_wakeword", lambda: None)

    transcripts = iter(["hello there", "and the weather"])

    async def fake_transcribe_pcm(pcm):
        return next(transcripts)

    async def fake_synthesize(text):
        return b"FAKEWAV"

    monkeypatch.setattr(voice, "transcribe_pcm", fake_transcribe_pcm)
    monkeypatch.setattr(voice, "synthesize", fake_synthesize)
    fake_acompletion.responses.append(make_text_response("Good evening, sir."))
    fake_acompletion.responses.append(make_text_response("Sunny, sir."))

    with TestClient(main.app) as client:
        with _device(client, ["mic", "speaker", "display"]) as ws:
            assert ws.receive_json() == {"type": "state", "value": "listening"}
            ws.send_bytes(_SILENCE)  # wake word (predict patched to 1.0)
            assert ws.receive_json() == {"type": "state", "value": "awake"}
            for _ in range(isolated_db.silence_frames_to_stop):
                ws.send_bytes(_SILENCE)
            assert ws.receive_json() == {"type": "state", "value": "processing"}
            assert ws.receive_json()["role"] == "user"
            assert ws.receive_json()["role"] == "jarvis"
            assert ws.receive_json()["type"] == "speak"
            assert ws.receive_json() == {"type": "speak_done"}
            ws.send_json({"type": "playback_done"})
            # Window open — on the wire it still reads "listening".
            assert ws.receive_json() == {"type": "state", "value": "listening"}
            # A voiced frame inside the window starts capture with NO wake word
            # (predict_wakeword isn't consulted in followup mode).
            ws.send_bytes(_VOICED)
            assert ws.receive_json() == {"type": "state", "value": "awake"}
            for _ in range(isolated_db.silence_frames_to_stop):
                ws.send_bytes(_SILENCE)
            assert ws.receive_json() == {"type": "state", "value": "processing"}
            assert ws.receive_json() == {
                "type": "display", "role": "user", "text": "and the weather",
            }
            reply = ws.receive_json()
            assert reply["role"] == "jarvis" and reply["text"] == "Sunny, sir."
            # Drain the delivery so the connection closes idle, not mid-chat.
            assert ws.receive_json()["type"] == "speak"
            assert ws.receive_json() == {"type": "speak_done"}
            ws.send_json({"type": "playback_done"})
            assert ws.receive_json() == {"type": "state", "value": "listening"}


def test_device_followup_window_expires_silently(fake_acompletion, monkeypatch, isolated_db):
    window_frames = _enable_followup(isolated_db, monkeypatch)
    # No wake word at all in this test — only the follow-up window could ever
    # start a capture, so anything after expiry proves the window closed.
    monkeypatch.setattr(voice, "predict_wakeword", lambda samples: 0.0)
    monkeypatch.setattr(voice, "reset_wakeword", lambda: None)

    async def fake_synthesize(text):
        return b"FAKEWAV"

    monkeypatch.setattr(voice, "synthesize", fake_synthesize)
    fake_acompletion.responses.append(make_text_response("Hello, sir."))

    with TestClient(main.app) as client:
        with _device(client, ["mic", "speaker", "display"]) as ws:
            assert ws.receive_json() == {"type": "state", "value": "listening"}
            ws.send_json({"type": "text", "text": "hi"})  # typed chat also opens the window
            assert ws.receive_json()["role"] == "user"
            assert ws.receive_json()["role"] == "jarvis"
            assert ws.receive_json()["type"] == "speak"
            assert ws.receive_json() == {"type": "speak_done"}
            ws.send_json({"type": "playback_done"})
            assert ws.receive_json() == {"type": "state", "value": "listening"}
            # Stay silent past the whole window...
            for _ in range(window_frames + 1):
                ws.send_bytes(_SILENCE)
            # ...then speech must NOT start a capture (back to wake-word-only).
            ws.send_bytes(_VOICED)
            ws.send_json({"type": "nonsense"})  # sync point
            assert ws.receive_json()["type"] == "error"


def test_device_followup_disabled_by_default(fake_acompletion, monkeypatch):
    # Without the setting, playback_done drops straight to wake-word listening —
    # a voiced frame does nothing (real settings: followup_window_seconds = 0).
    monkeypatch.setattr(voice, "predict_wakeword", lambda samples: 0.0)
    monkeypatch.setattr(voice, "reset_wakeword", lambda: None)

    async def fake_synthesize(text):
        return b"FAKEWAV"

    monkeypatch.setattr(voice, "synthesize", fake_synthesize)
    fake_acompletion.responses.append(make_text_response("Hello, sir."))

    with TestClient(main.app) as client:
        with _device(client, ["mic", "speaker", "display"]) as ws:
            assert ws.receive_json() == {"type": "state", "value": "listening"}
            ws.send_json({"type": "text", "text": "hi"})
            assert ws.receive_json()["role"] == "user"
            assert ws.receive_json()["role"] == "jarvis"
            assert ws.receive_json()["type"] == "speak"
            assert ws.receive_json() == {"type": "speak_done"}
            ws.send_json({"type": "playback_done"})
            assert ws.receive_json() == {"type": "state", "value": "listening"}
            ws.send_bytes(_VOICED)  # no window — must not start capture
            ws.send_json({"type": "nonsense"})  # sync point
            assert ws.receive_json()["type"] == "error"
