"""Runtime configuration and launch command for the local calendar server."""
import sys
from configparser import ConfigParser
from pathlib import Path

from passlib.apache import HtpasswdFile

READY_HEADER = "X-Jarvis-Calendar-Instance"


def prepare_config(data_dir: Path, port: int, password: str, instance_id: str) -> Path:
    if not 1 <= port <= 65535:
        raise ValueError("Calendar port must be between 1 and 65535.")

    data_dir = data_dir.resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    credentials = data_dir / "htpasswd"
    users = HtpasswdFile(str(credentials), new=not credentials.exists(), default_scheme="apr_md5_crypt")
    if not users.check_password("jarvis", password):
        users.set_password("jarvis", password)
        users.save()

    config = ConfigParser(interpolation=None)
    config["server"] = {"hosts": f"127.0.0.1:{port}"}
    config["auth"] = {
        "type": "htpasswd",
        "htpasswd_filename": credentials.name,
        "htpasswd_encryption": "md5",
    }
    config["storage"] = {
        "type": "multifilesystem",
        "filesystem_folder": "collections",
    }
    config["logging"] = {"level": "warning"}
    config["headers"] = {READY_HEADER: instance_id}
    path = data_dir / "radicale.conf"
    with path.open("w", encoding="utf-8") as stream:
        config.write(stream)
    return path


def command(config_path: Path) -> list[str]:
    mode = ["--radicale"] if getattr(sys, "frozen", False) else ["-m", "radicale"]
    return [sys.executable, *mode, "--config", config_path.name]
