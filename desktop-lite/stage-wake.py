"""Stage openWakeWord's "hey jarvis" models alongside the Windows app."""
import hashlib
import sys
import urllib.request
from pathlib import Path

RELEASE = "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/"
FILES = {
    "melspectrogram.onnx": "ba2b0e0f8b7b875369a2c89cb13360ff53bac436f2895cced9f479fa65eb176f",
    "embedding_model.onnx": "70d164290c1d095d1d4ee149bc5e00543250a7316b59f31d056cff7bd3075c1f",
    "hey_jarvis_v0.1.onnx": "94a13cfe60075b132f6a472e7e462e8123ee70861bc3fb58434a73712ee0d2cb",
}
NOTICE = """openWakeWord models (https://github.com/dscripka/openWakeWord), release v0.5.1.
melspectrogram.onnx and embedding_model.onnx: Apache License 2.0.
hey_jarvis_v0.1.onnx: Creative Commons Attribution-NonCommercial-ShareAlike 4.0
(https://creativecommons.org/licenses/by-nc-sa/4.0/). Non-commercial use only.
"""


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stage(destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for name, expected in FILES.items():
        target = destination / name
        if target.is_file() and digest(target) == expected:
            continue
        with urllib.request.urlopen(RELEASE + name, timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != expected:
            raise SystemExit(f"{name} from the openWakeWord release does not match its pinned SHA-256.")
        target.write_bytes(data)
    (destination / "LICENSE.txt").write_text(NOTICE, encoding="utf-8")


if __name__ == "__main__":
    stage(Path(sys.argv[1]))
