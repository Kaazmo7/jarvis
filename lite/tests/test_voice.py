import hashlib
import io
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, patch

import httpx
import numpy as np

from lite import voice


class KokoroPackTests(unittest.TestCase):
    FILES = {"kokoro-v1.0.onnx": b"model-bytes", "voices-v1.0.bin": b"voice-bytes"}

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / "voice"
        sums = {name: hashlib.sha256(data).hexdigest() for name, data in self.FILES.items()}
        sizes = {name: len(data) for name, data in self.FILES.items()}
        for target, values in ((voice.KOKORO_SHA256, sums), (voice.KOKORO_SIZES, sizes)):
            patcher = patch.dict(target, values, clear=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        # Never read full Jarvis's real voice files in these tests.
        patcher = patch.object(voice.sys, "frozen", True, create=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_download(self, fetch):
        pack = voice.KokoroPack(self.folder, fetch=fetch)
        self.assertEqual(pack.state, "missing")
        with patch.object(voice, "warm_speech"), patch.object(voice.threading, "Thread") as thread:
            pack.ensure()
            thread.call_args.kwargs["target"]()
        return pack

    def test_downloads_verify_and_become_ready(self):
        fetched = []

        def fetch(url):
            fetched.append(url.rsplit("/", 1)[1])
            data = self.FILES[url.rsplit("/", 1)[1]]
            yield data[:4]
            yield data[4:]

        pack = self.run_download(fetch)
        self.assertEqual(pack.status(), {"state": "ready", "done": 22, "total": 22, "error": ""})
        self.assertEqual(fetched, list(self.FILES))
        self.assertEqual((self.folder / "voices-v1.0.bin").read_bytes(), b"voice-bytes")
        self.assertTrue(voice.KokoroPack(self.folder).ready())

    def test_a_corrupt_download_is_discarded(self):
        pack = self.run_download(lambda url: iter([b"x" * 11]))
        self.assertEqual(pack.state, "failed")
        self.assertIn("did not match its expected checksum", pack.error)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_a_network_failure_asks_to_check_the_connection(self):
        def fetch(url):
            raise httpx.ConnectError("offline")
            yield b""

        with self.assertLogs("lite.voice", "WARNING"):
            pack = self.run_download(fetch)
        self.assertEqual(pack.state, "failed")
        self.assertEqual(pack.error, "Check your internet connection, then try again.")


class VoiceTests(unittest.TestCase):
    def test_kokoro_reply_is_16_bit_mono_wave(self):
        model = Mock()
        model.create.return_value = (np.array([0.0, 0.5, -1.5], dtype=np.float32), 24000)
        with patch.object(voice, "kokoro_available", return_value=True), patch.object(voice, "_kokoro", return_value=model):
            audio = voice.speak("Hello there.")
        model.create.assert_called_once_with("Hello there.", voice=voice.KOKORO_VOICE, speed=1.0, lang="en-us")
        with wave.open(io.BytesIO(audio)) as file:
            self.assertEqual((file.getnchannels(), file.getsampwidth(), file.getframerate()), (1, 2, 24000))
            samples = np.frombuffer(file.readframes(3), dtype="<i2")
        self.assertEqual(samples.tolist(), [0, 16383, -32767])

    def test_a_kokoro_failure_falls_back_to_windows_speech(self):
        with (
            patch.object(voice, "kokoro_available", return_value=True),
            patch.object(voice, "_kokoro", side_effect=RuntimeError("espeak missing")),
            patch.object(voice, "_windows_speech", return_value=b"RIFF-windows") as windows,
            self.assertLogs("lite.voice", "WARNING"),
        ):
            self.assertEqual(voice.speak("Hello."), b"RIFF-windows")
        windows.assert_called_once_with("Hello.")

    def test_without_kokoro_files_windows_speech_is_used(self):
        with patch.object(voice, "kokoro_available", return_value=False), \
                patch.object(voice, "_windows_speech", return_value=b"RIFF-windows"):
            self.assertEqual(voice.speak("Hello."), b"RIFF-windows")
