"""Milestone V — install-root resolution (config.install_root), incl. the
JARVIS_HOME override for frozen builds. The frozen branch never runs under
pytest (sys.frozen is unset), so exercise it by monkeypatching sys.frozen."""
import sys
from pathlib import Path

import config


def test_install_root_dev_is_relative_to_source(monkeypatch):
    # Not frozen (normal pytest run): the project root is backend/'s parent.
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert config.install_root() == Path(config.__file__).resolve().parent.parent


def test_install_root_frozen_uses_jarvis_home(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    assert config.install_root() == tmp_path


def test_install_root_frozen_falls_back_without_jarvis_home(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delenv("JARVIS_HOME", raising=False)
    assert config.install_root() == config._DEFAULT_INSTALL_ROOT
