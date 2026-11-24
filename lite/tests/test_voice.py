import io
import unittest
import wave
from unittest.mock import Mock, patch

import numpy as np

from lite import voice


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
