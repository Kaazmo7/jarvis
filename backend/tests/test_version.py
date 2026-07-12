"""Milestone AQ (step 1) — build version surfacing.

Model-free. In a dev run no build_info.json is bundled, so get_version reports a
"dev" build; the installer stamps a real one that PyInstaller bundles.
"""
import json

from fastapi.testclient import TestClient

import main
import version


def test_dev_default_when_no_build_info(monkeypatch, tmp_path):
    monkeypatch.setattr(version, "_build_info_path", lambda: tmp_path / "absent.json")
    assert version.get_version() == {"version": "dev", "build_date": None}


def test_reads_bundled_build_info(monkeypatch, tmp_path):
    path = tmp_path / "build_info.json"
    path.write_text(json.dumps({"version": "1.2.3", "build_date": "2026-07-12"}), encoding="utf-8")
    monkeypatch.setattr(version, "_build_info_path", lambda: path)
    assert version.get_version() == {"version": "1.2.3", "build_date": "2026-07-12"}


def test_malformed_build_info_falls_back(monkeypatch, tmp_path):
    path = tmp_path / "build_info.json"
    path.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(version, "_build_info_path", lambda: path)
    assert version.get_version() == {"version": "dev", "build_date": None}


def test_health_carries_version():
    with TestClient(main.app) as client:
        body = client.get("/health").json()
    assert body["status"] == "ok"
    assert "version" in body and "build_date" in body  # dev run -> version "dev"
