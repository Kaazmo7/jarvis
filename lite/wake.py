"""Local "Hey Jarvis" wake-word listener for the Hey Jarvis plugin.

Audio never leaves this process: frames go through openWakeWord's three ONNX
models (melspectrogram -> speech embedding -> hey_jarvis) on the CPU. The
listener tells the desktop shell about a detection with a stdout line.
"""
import logging
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np

FRAME = 1280            # 80 ms at 16 kHz, openWakeWord's streaming step
SAMPLE_RATE = 16_000
THRESHOLD = 0.5
CAPTURE_PAUSE = 30.0    # seconds to ignore the mic after a wake while the window records
MODEL_FILES = ("melspectrogram.onnx", "embedding_model.onnx", "hey_jarvis_v0.1.onnx")
log = logging.getLogger(__name__)


def models_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).with_name("wake-models")
    return Path(__file__).resolve().parents[1] / "desktop-lite" / ".build" / "wake-models"


def announce(line: str) -> None:
    print(line, flush=True)


class Detector:
    """Streaming port of openWakeWord's AudioFeatures + Model.predict for one model."""

    def __init__(self, folder: Path):
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.inter_op_num_threads = 1
        options.intra_op_num_threads = 1

        def session(name):
            return ort.InferenceSession(str(folder / name), options, providers=["CPUExecutionProvider"])

        self.mel, self.embed, self.wake = (session(name) for name in MODEL_FILES)
        self.window = self.wake.get_inputs()[0].shape[1]
        self.reset()

    def reset(self):
        self.audio = np.empty(0, dtype=np.int16)
        self.mels = np.ones((76, 32), dtype=np.float32)
        self.features = np.empty((0, 96), dtype=np.float32)
        # Like openWakeWord, start from embeddings of low noise rather than silence.
        noise = np.random.default_rng().integers(-1000, 1000, SAMPLE_RATE * 4, dtype=np.int16)
        for start in range(0, len(noise), FRAME):
            self._advance(noise[start:start + FRAME])

    def _run(self, session, value):
        return session.run(None, {session.get_inputs()[0].name: value})[0]

    def _advance(self, frame: np.ndarray):
        # Each 80 ms step adds 8 mel frames, computed with 3 frames (480 samples) of overlap.
        self.audio = np.concatenate((self.audio, frame))[-(FRAME + 480):]
        mel = np.squeeze(self._run(self.mel, self.audio[None].astype(np.float32))) / 10 + 2
        self.mels = np.vstack((self.mels, mel))[-970:]
        embedding = self._run(self.embed, self.mels[-76:][None, :, :, None].astype(np.float32))
        self.features = np.vstack((self.features, embedding.reshape(-1, 96)))[-120:]

    def predict(self, frame: np.ndarray) -> float:
        self._advance(frame)
        return float(np.squeeze(self._run(self.wake, self.features[-self.window:][None].astype(np.float32))))


def open_microphone():
    import sounddevice

    stream = sounddevice.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=FRAME)
    stream.start()
    return stream


class Listener:
    def __init__(self, enabled: Callable[[], bool], *, folder: Path | None = None, emit=announce,
                 microphone=open_microphone, detector=Detector, clock=time.monotonic):
        self.enabled = enabled
        self.folder = folder or models_dir()
        self.emit = emit
        self.microphone = microphone
        self.detector = detector
        self.clock = clock
        self.listening = False
        self.error = ""
        # Decaying peaks for the "hears you" meter: mic RMS (0-1) and wake-word match (0-1).
        self.level = 0.0
        self.score = 0.0
        self.paused_until = 0.0
        self.background = None
        self._stop = threading.Event()
        self._thread = None

    def available(self) -> bool:
        return sys.platform == "win32" and all((self.folder / name).is_file() for name in MODEL_FILES)

    def start(self):
        self._thread = threading.Thread(target=self._loop, name="jarvis-lite-wake", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)

    def resume(self):
        self.paused_until = 0.0

    def _wanted(self) -> bool:
        try:
            wanted = self.available() and self.enabled()
        except Exception:
            wanted = False
        # The desktop shell keeps the app in the tray and starts it at sign-in only while this is on.
        if wanted != self.background:
            self.background = wanted
            self.emit(f"JARVIS_LITE_BACKGROUND={int(wanted)}")
        return wanted

    def _loop(self):
        while not self._stop.is_set():
            if not self._wanted():
                self._stop.wait(1)
                continue
            try:
                self._listen()
                self.error = ""
            except Exception as error:
                log.warning("The wake-word listener stopped.", exc_info=True)
                self.error = ("Could not open the microphone. Check that one is connected and that Windows "
                              "allows desktop apps to use it.") if "PortAudio" in repr(error) or isinstance(
                    error, OSError) else "The wake-word listener stopped unexpectedly."
                self._stop.wait(5)
            finally:
                self.listening = False
                self.level = self.score = 0.0

    def _listen(self):
        detector = self.detector(self.folder)
        stream = self.microphone()
        try:
            self.listening = True
            checked = self.clock()
            while not self._stop.is_set():
                if self.clock() - checked >= 1:
                    if not self._wanted():
                        return
                    checked = self.clock()
                frame, _ = stream.read(FRAME)
                frame = np.asarray(frame, dtype=np.int16).reshape(-1)
                rms = float(np.sqrt(np.mean(frame.astype(np.float32) ** 2))) / 32768
                self.level = max(rms, self.level * 0.8)
                if self.clock() < self.paused_until:
                    continue
                score = detector.predict(frame)
                self.score = max(score, self.score * 0.85)
                if score >= THRESHOLD:
                    self.paused_until = self.clock() + CAPTURE_PAUSE
                    detector.reset()
                    self.emit("JARVIS_LITE_WAKE")
        finally:
            stream.close()
