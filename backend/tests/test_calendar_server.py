import runpy
import sys
from configparser import ConfigParser
from pathlib import Path

import pytest
from passlib.apache import HtpasswdFile

import calendar_server
import main


def test_calendar_config_uses_custom_port_and_preserves_collections(tmp_path):
    data_dir = tmp_path / "Jarvis Calendar"
    path = calendar_server.prepare_config(data_dir, 15324, "initial-password", "test-instance")
    config = ConfigParser(interpolation=None)
    config.read(path, encoding="utf-8")
    assert config["server"]["hosts"] == "127.0.0.1:15324"
    assert config["auth"]["htpasswd_filename"] == "htpasswd"
    assert config["auth"]["htpasswd_encryption"] == "md5"
    assert config["headers"][calendar_server.READY_HEADER] == "test-instance"
    collections = data_dir / config["storage"]["filesystem_folder"]
    assert collections == data_dir / "collections"
    collections.mkdir()
    marker = collections / "saved-event"
    marker.touch()

    users = HtpasswdFile(str(data_dir / "htpasswd"))
    assert users.check_password("jarvis", "initial-password")
    calendar_server.prepare_config(data_dir, 15324, "changed-password", "next-instance")
    users.load()
    assert users.check_password("jarvis", "changed-password")
    assert not users.check_password("jarvis", "initial-password")
    assert marker.is_file()


def test_calendar_command_distinguishes_source_and_packaged_process(tmp_path, monkeypatch):
    config = tmp_path / "radicale.conf"
    assert calendar_server.command(config) == [sys.executable, "-m", "radicale", "--config", config.name]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert calendar_server.command(config) == [sys.executable, "--radicale", "--config", config.name]


def test_packaged_calendar_dispatch_passes_through_arguments(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["jarvis-backend", "--radicale", "--config", "calendar config"])
    dispatched = []

    def run_module(name, **_kwargs):
        dispatched.append((name, sys.argv[1:]))

    monkeypatch.setattr(runpy, "run_module", run_module)
    entry = Path(calendar_server.__file__).with_name("run_packaged.py")
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(entry), run_name="__main__")
    assert exit_info.value.code == 0
    assert dispatched == [("radicale", ["--config", "calendar config"])]


def test_calendar_readiness_requires_the_current_instance(monkeypatch):
    class Response:
        headers = {calendar_server.READY_HEADER: "older-instance"}

    def get(url, **kwargs):
        assert url == "http://127.0.0.1:15324/"
        assert kwargs["allow_redirects"] is False
        return Response()

    monkeypatch.setattr(main._requests, "get", get)
    assert not main._radicale_ready(15324, "current-instance")
    assert main._radicale_ready(15324, "older-instance")
