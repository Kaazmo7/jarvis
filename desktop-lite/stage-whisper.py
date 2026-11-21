"""Stage the model weights alongside the Windows app for offline dictation."""
import shutil
import sys
from pathlib import Path

from faster_whisper.utils import download_model
from huggingface_hub.errors import LocalEntryNotFoundError

REVISION = "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66"
FILES = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")


def stage(destination: Path) -> None:
    try:
        snapshot = Path(download_model("base", revision=REVISION, local_files_only=True))
    except LocalEntryNotFoundError:
        snapshot = Path(download_model("base", revision=REVISION))
    destination.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        shutil.copyfile(snapshot / name, destination / name)
    shutil.copyfile(Path(__file__).with_name("whisper-LICENSE.txt"), destination / "LICENSE.txt")


if __name__ == "__main__":
    stage(Path(sys.argv[1]))
