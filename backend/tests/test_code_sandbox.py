"""Milestone AP — contained code execution (sandbox tier for run_code).

No Docker needed: subprocess.run is faked so the tests assert command
construction (network-none, caps, scratch mount), the degrade messages when the
docker binary is missing or the daemon can't run the container, that powershell
and run_shell are untouched by the flag, and env hygiene on the host path.
"""
import os
import subprocess
import types

import pytest

from tools import computer


class _FakeCompleted:
    def __init__(self, stdout="", stderr="", returncode=0):
        self.stdout, self.stderr, self.returncode = stdout, stderr, returncode


@pytest.fixture
def capture_run(monkeypatch):
    """Record every subprocess.run call and return a canned success result."""
    holder = types.SimpleNamespace(calls=[], result=_FakeCompleted(stdout="ok"))

    def _run(args, **kwargs):
        holder.calls.append({"args": args, "kwargs": kwargs})
        return holder.result

    monkeypatch.setattr(computer.subprocess, "run", _run)
    return holder


def _sandbox(monkeypatch, mode):
    monkeypatch.setattr(computer, "get_settings", lambda: types.SimpleNamespace(code_sandbox=mode))


# --- docker command construction ---------------------------------------------


def test_sandbox_python_builds_docker_command(capture_run, monkeypatch):
    _sandbox(monkeypatch, "docker")
    computer._run_code("python", "print(2 + 2)")

    args = capture_run.calls[0]["args"]
    assert args[:3] == ["docker", "run", "--rm"]
    assert "--network" in args and args[args.index("--network") + 1] == "none"
    assert args[args.index("--memory") + 1] == computer._DOCKER_MEMORY
    assert args[args.index("--cpus") + 1] == computer._DOCKER_CPUS
    assert computer._DOCKER_IMAGE in args
    # scratch dir mounted at /work, and the code is passed to python -c
    mount = args[args.index("-v") + 1]
    assert mount.endswith(":/work")
    assert args[-3:] == ["python", "-c", "print(2 + 2)"]


def test_sandbox_python_uses_minimal_env(capture_run, monkeypatch):
    _sandbox(monkeypatch, "docker")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret")
    computer._run_code("python", "print(1)")
    env = capture_run.calls[0]["kwargs"]["env"]
    assert "ANTHROPIC_API_KEY" not in env  # secrets never reach the docker CLI child


# --- degrade paths (never a silent host fallback) ----------------------------


def test_docker_missing_binary_degrades(monkeypatch):
    _sandbox(monkeypatch, "docker")

    def _no_docker(args, **kwargs):
        raise FileNotFoundError("docker")

    monkeypatch.setattr(computer.subprocess, "run", _no_docker)
    out = computer._run_code("python", "print(1)")
    assert out == computer._DOCKER_MISSING_MSG
    assert "off" in out.lower()  # names the fix


def test_docker_daemon_down_degrades(monkeypatch):
    _sandbox(monkeypatch, "docker")

    def _daemon_down(args, **kwargs):
        return _FakeCompleted(stderr="Cannot connect to the Docker daemon", returncode=125)

    monkeypatch.setattr(computer.subprocess, "run", _daemon_down)
    out = computer._run_code("python", "print(1)")
    assert out.startswith(computer._DOCKER_BROKEN_MSG)
    assert "Cannot connect to the Docker daemon" in out


# --- the flag never touches powershell / run_shell ---------------------------


def test_sandbox_flag_does_not_affect_powershell(capture_run, monkeypatch):
    _sandbox(monkeypatch, "docker")
    computer._run_code("powershell", "Get-Date")
    args = capture_run.calls[0]["args"]
    assert args[0] == "powershell"  # host, not docker, even with the flag on


def test_sandbox_flag_does_not_affect_run_shell(capture_run, monkeypatch):
    _sandbox(monkeypatch, "docker")
    computer._run_shell("dir")
    args = capture_run.calls[0]["args"]
    shell = "cmd" if os.name == "nt" else "/bin/sh"  # host shell, never docker
    assert args[0] == shell and "docker" not in args


def test_host_python_when_sandbox_off(capture_run, monkeypatch):
    _sandbox(monkeypatch, "off")
    computer._run_code("python", "print(1)")
    args = capture_run.calls[0]["args"]
    assert "docker" not in args
    assert args[1:] == ["-c", "print(1)"]  # sys.executable -c code


# --- env hygiene -------------------------------------------------------------


def test_minimal_env_drops_secrets_keeps_essentials(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_secret")
    monkeypatch.setenv("PATH", "/usr/bin")
    env = computer._minimal_env()
    assert "GITHUB_TOKEN" not in env
    assert "PATH" in env


def test_run_shell_uses_minimal_env(capture_run, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-x")
    computer._run_shell("echo hi")
    env = capture_run.calls[0]["kwargs"]["env"]
    assert "OPENAI_API_KEY" not in env
