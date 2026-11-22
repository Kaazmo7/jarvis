import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import numpy as np
from fastapi.testclient import TestClient

from lite import wake
from lite.server import create_app
from lite.settings import Settings


class FakeStream:
    def __init__(self, scores):
        self.scores = scores
        self.closed = False

    def read(self, frames):
        time.sleep(0.002)
        return np.zeros((frames, 1), dtype=np.int16), False

    def close(self):
        self.closed = True


class FakeDetector:
    def __init__(self, scores):
        self.scores = scores
        self.resets = 0

    def __call__(self, folder):
        return self

    def predict(self, frame):
        assert frame.shape == (wake.FRAME,) and frame.dtype == np.int16
        return self.scores.pop(0) if self.scores else 0.0

    def reset(self):
        self.resets += 1


class ListenerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        for name in wake.MODEL_FILES:
            (self.folder / name).write_bytes(b"model")
        self.lines = []
        self.enabled = True

    def listener(self, detector, stream):
        listener = wake.Listener(lambda: self.enabled, folder=self.folder, emit=self.lines.append,
                                 microphone=lambda: stream, detector=detector)
        self.addCleanup(listener.stop)
        return listener

    def wait_for(self, condition):
        deadline = time.monotonic() + 3
        while not condition():
            if time.monotonic() > deadline:
                self.fail(f"Timed out; emitted {self.lines}")
            time.sleep(0.01)

    @patch.object(wake.sys, "platform", "win32")
    def test_a_wake_is_announced_once_then_paused_until_resumed(self):
        detector = FakeDetector([0.1, 0.9, 0.95, 0.97])
        stream = FakeStream(None)
        listener = self.listener(detector, stream)
        listener.start()
        self.wait_for(lambda: "JARVIS_LITE_WAKE" in self.lines)
        self.assertEqual(self.lines[0], "JARVIS_LITE_BACKGROUND=1")
        time.sleep(0.1)
        self.assertEqual(self.lines.count("JARVIS_LITE_WAKE"), 1)
        self.assertEqual(detector.resets, 1)
        self.assertGreaterEqual(listener.score, 0.5)
        self.assertEqual(listener.level, 0.0)
        self.assertEqual(detector.scores, [0.95, 0.97])
        listener.resume()
        self.wait_for(lambda: self.lines.count("JARVIS_LITE_WAKE") == 2)

    @patch.object(wake.sys, "platform", "win32")
    def test_turning_the_plugin_off_closes_the_microphone_and_leaves_background_mode(self):
        stream = FakeStream(None)
        listener = self.listener(FakeDetector([]), stream)
        clock = [0.0]
        listener.clock = lambda: clock[0]
        listener.start()
        self.wait_for(lambda: listener.listening)
        self.enabled = False
        clock[0] = 5.0
        self.wait_for(lambda: stream.closed)
        self.wait_for(lambda: "JARVIS_LITE_BACKGROUND=0" in self.lines)
        self.assertFalse(listener.listening)

    @patch.object(wake.sys, "platform", "win32")
    def test_missing_models_never_open_the_microphone(self):
        (self.folder / "hey_jarvis_v0.1.onnx").unlink()
        opened = threading.Event()
        listener = wake.Listener(lambda: True, folder=self.folder, emit=self.lines.append,
                                 microphone=opened.set, detector=FakeDetector([]))
        self.addCleanup(listener.stop)
        listener.start()
        self.wait_for(lambda: self.lines)
        self.assertEqual(self.lines, ["JARVIS_LITE_BACKGROUND=0"])
        self.assertFalse(opened.is_set())


class WakeRouteTests(unittest.TestCase):
    def test_status_reports_the_listener_and_resume_needs_the_local_origin(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        settings = Settings(home=Path(folder.name), api_key="test-only-key")
        with patch("lite.server.NvidiaKeyVault") as vault:
            vault.return_value.read.return_value = None
            app = create_app(settings, transport=httpx.MockTransport(lambda request: httpx.Response(500)))
        with TestClient(app, base_url="http://localhost:8001", client=("127.0.0.1", 40000)) as client:
            self.assertEqual(client.get("/api/wake/level").json(), {"listening": False, "level": 0.0, "score": 0.0})
            status = client.get("/api/status").json()["wake_word"]
            self.assertEqual(set(status), {"available", "listening", "error"})
            self.assertFalse(status["listening"])
            names = [plugin["id"] for plugin in client.get("/api/plugins").json()["plugins"]]
            self.assertIn("wake-word", names)
            self.assertEqual(client.post("/api/wake/resume", headers={"Origin": "http://localhost:8001"}).status_code, 204)
            self.assertEqual(client.post("/api/wake/resume", headers={"Origin": "https://evil.example"}).status_code, 403)
            # Hey Jarvis alone allows local transcription of the request it hears.
            client.put("/api/plugins/wake-word", json={"enabled": True},
                       headers={"Origin": "http://localhost:8001"}).raise_for_status()
            with patch("lite.server.find_spec", return_value=object()), \
                    patch("lite.server.voice.transcribe", return_value="what time is it") as transcribe:
                reply = client.post("/api/transcribe", content=b"audio", headers={
                    "Origin": "http://localhost:8001", "Content-Type": "audio/webm"})
            self.assertEqual(reply.json(), {"text": "what time is it"})
            transcribe.assert_called_once_with(b"audio")
            # It also answers aloud with the Windows voice, without the Voice plugin.
            with patch.object(wake.sys, "platform", "win32"), patch("lite.server.sys") as platform,                     patch("lite.server.voice.speak", return_value=b"RIFFwave") as speak:
                platform.platform = "win32"
                self.assertTrue(client.get("/api/status").json()["voice_playback"])
                spoken = client.post("/api/voice/speak", json={"text": "It is noon."},
                                     headers={"Origin": "http://localhost:8001"})
            self.assertEqual(spoken.content, b"RIFFwave")
            speak.assert_called_once_with("It is noon.")
