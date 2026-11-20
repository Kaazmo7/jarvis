"""Build the native PyInstaller sidecar used by desktop release CI."""
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

root = Path(__file__).resolve().parents[1]
backend = root / "backend"
version = json.loads((root / "desktop" / "package.json").read_text())["version"]
(backend / "build_info.json").write_text(json.dumps({"version": version, "build_date": str(date.today())}))
collect = ["ctranslate2", "onnxruntime", "av", "litellm", "tiktoken_ext", "faster_whisper", "piper", "kokoro_onnx", "espeakng_loader", "phonemizer", "language_tags", "csvw", "segments", "sounddevice", "keyring", "radicale"]
if sys.platform == "win32":
    collect.append("winpty")
cmd = [sys.executable, "-m", "PyInstaller", "--onefile", "--noconfirm", "--name", "jarvis-backend"]
for package in collect:
    cmd += ["--collect-all", package]
cmd += ["--exclude-module", "torch", "--exclude-module", "diffusers", "--exclude-module", "transformers", "--exclude-module", "accelerate", "--add-data", f"build_info.json{os.pathsep}.", "run_packaged.py"]
subprocess.run(cmd, cwd=backend, check=True)
