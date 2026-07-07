"""Tests for envfile.write_env_values — always against a tmp .env, never the real one."""

import os

import pytest

import envfile
from config import Settings

_SAMPLE = """\
# Auth section
JARVIS_USERNAME=admin
JARVIS_PASSWORD=changeme

# LLM — pick a provider
LLM_PROVIDER=ollama
# WAKEWORD_THRESHOLD=0.6
CORS_ORIGINS=["http://localhost:3000"]
"""


@pytest.fixture
def tmp_env(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text(_SAMPLE, encoding="utf-8")
    monkeypatch.setattr(envfile, "ENV_PATH", path)
    # write_env_values also updates os.environ — isolate that per-test.
    monkeypatch.setattr(os, "environ", os.environ.copy())
    return path


def test_update_in_place_preserves_everything_else(tmp_env):
    envfile.write_env_values({"LLM_PROVIDER": "claude"})
    lines = tmp_env.read_text(encoding="utf-8").splitlines()
    assert "LLM_PROVIDER=claude" in lines
    # Comments, blank lines, ordering, and untouched keys survive.
    assert lines[0] == "# Auth section"
    assert lines[1] == "JARVIS_USERNAME=admin"
    assert lines[3] == ""
    assert "JARVIS_PASSWORD=changeme" in lines
    assert lines.index("JARVIS_USERNAME=admin") < lines.index("LLM_PROVIDER=claude")


def test_commented_key_stays_commented_and_real_line_appended(tmp_env):
    envfile.write_env_values({"WAKEWORD_THRESHOLD": "0.7"})
    lines = tmp_env.read_text(encoding="utf-8").splitlines()
    assert "# WAKEWORD_THRESHOLD=0.6" in lines
    assert lines[-1] == "WAKEWORD_THRESHOLD=0.7"


def test_missing_key_appended(tmp_env):
    envfile.write_env_values({"GITHUB_TOKEN": "ghp_abc123"})
    assert tmp_env.read_text(encoding="utf-8").splitlines()[-1] == "GITHUB_TOKEN=ghp_abc123"


def test_creates_file_when_absent(tmp_path, monkeypatch):
    path = tmp_path / "missing" / ".env"
    path.parent.mkdir()
    monkeypatch.setattr(envfile, "ENV_PATH", path)
    monkeypatch.setattr(os, "environ", os.environ.copy())
    envfile.write_env_values({"LLM_PROVIDER": "ollama"})
    assert path.read_text(encoding="utf-8") == "LLM_PROVIDER=ollama\n"


def test_cors_origins_json_list_round_trips_through_settings(tmp_env):
    envfile.write_env_values({"CORS_ORIGINS": '["http://localhost:3000", "http://jarvis.local"]'})
    settings = Settings(_env_file=tmp_env)
    assert settings.cors_origins == ["http://localhost:3000", "http://jarvis.local"]


def test_write_syncs_os_environ(tmp_env):
    # litellm's load_dotenv puts .env keys into os.environ at startup, which
    # would otherwise shadow the rewritten file in a fresh Settings().
    envfile.write_env_values({"LLM_PROVIDER": "claude"})
    assert os.environ["LLM_PROVIDER"] == "claude"


def test_newline_in_value_rejected(tmp_env):
    before = tmp_env.read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        envfile.write_env_values({"GITHUB_TOKEN": "abc\nJARVIS_PASSWORD=pwned"})
    with pytest.raises(ValueError):
        envfile.write_env_values({"GITHUB_TOKEN": "abc\rdef"})
    assert tmp_env.read_text(encoding="utf-8") == before
