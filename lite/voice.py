"""Optional local transcription. Import Whisper only on the first recording."""
import os
import subprocess
import sys
from functools import lru_cache
from io import BytesIO
from pathlib import Path

_WINDOWS_SPEECH = """
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$reader = [IO.StreamReader]::new([Console]::OpenStandardInput(), [Text.Encoding]::UTF8)
$wave = [IO.MemoryStream]::new()
$speaker = [System.Speech.Synthesis.SpeechSynthesizer]::new()
try {
    $speaker.SetOutputToWaveStream($wave)
    $speaker.Speak($reader.ReadToEnd())
    $speaker.SetOutputToNull()
    $wave.WriteTo([Console]::OpenStandardOutput())
} finally {
    $speaker.Dispose()
    $wave.Dispose()
    $reader.Dispose()
}
"""


@lru_cache(maxsize=1)
def _model():
    from faster_whisper import WhisperModel

    bundled = Path(sys.executable).with_name("whisper-base")
    if getattr(sys, "frozen", False) and not bundled.is_dir():
        raise RuntimeError("The bundled Whisper model is missing.")
    model = str(bundled) if getattr(sys, "frozen", False) else "base"
    return WhisperModel(model, device="cpu", compute_type="int8")


def transcribe(audio: bytes) -> str:
    segments, _ = _model().transcribe(BytesIO(audio), beam_size=1, vad_filter=True)
    return " ".join(segment.text.strip() for segment in segments).strip()


def speak(text: str) -> bytes:
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run(
        [str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _WINDOWS_SPEECH],
        input=text.encode("utf-8"), capture_output=True, timeout=25,
        creationflags=subprocess.CREATE_NO_WINDOW, check=True,
    )
    if not result.stdout.startswith(b"RIFF"):
        raise RuntimeError("Windows did not return wave audio.")
    return result.stdout
