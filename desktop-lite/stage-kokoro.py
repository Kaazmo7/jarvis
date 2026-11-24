"""Stage the Kokoro voice (model + voice pack) alongside the Windows app.

The full-precision model is used on purpose: on a 12-thread laptop CPU the int8
model synthesized at 0.4x real time versus 1.6x for this one.
"""
import hashlib
import shutil
import sys
import urllib.request
from pathlib import Path

# The same release full Jarvis downloads from (backend/setup_api.py). GitHub
# publishes no checksums for it, so these were recorded on first download.
RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
FILES = {
    "kokoro-v1.0.onnx": "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5",
    "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}
NOTICE = """Kokoro voice (https://huggingface.co/hexgrad/Kokoro-82M): Apache License 2.0.
ONNX export and voice pack from kokoro-onnx (https://github.com/thewh1teagle/kokoro-onnx), model-files-v1.0: MIT License.
Pronunciation uses espeak-ng (https://github.com/espeak-ng/espeak-ng), GPL-3.0, bundled by espeakng-loader.
"""
ROOT = Path(__file__).resolve().parents[1]


def digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            sha.update(block)
    return sha.hexdigest()


def stage(destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for name, expected in FILES.items():
        target = destination / name
        if target.is_file() and digest(target) == expected:
            continue
        # Full Jarvis may already have the voice pack; reuse it instead of downloading.
        local = ROOT / "backend" / "voice_models" / name
        if local.is_file() and digest(local) == expected:
            shutil.copyfile(local, target)
            continue
        partial = target.with_suffix(target.suffix + ".part")
        with urllib.request.urlopen(RELEASE + name, timeout=120) as response, partial.open("wb") as file:
            shutil.copyfileobj(response, file)
        if digest(partial) != expected:
            partial.unlink()
            raise SystemExit(f"{name} from the kokoro-onnx release does not match its pinned SHA-256.")
        partial.replace(target)
    (destination / "LICENSE.txt").write_text(NOTICE, encoding="utf-8")


if __name__ == "__main__":
    stage(Path(sys.argv[1]))
