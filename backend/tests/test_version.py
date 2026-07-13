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


def test_reads_build_info_with_utf8_bom(monkeypatch, tmp_path):
    # The real build writes this file via PowerShell, which prepends a UTF-8 BOM;
    # get_version must still parse it (else it silently degrades to "dev" and the
    # update check turns off). utf-8-sig on the read handles it.
    path = tmp_path / "build_info.json"
    path.write_bytes(b"\xef\xbb\xbf" + b'{"version": "1.0.1", "build_date": "2026-07-13"}')
    monkeypatch.setattr(version, "_build_info_path", lambda: path)
    assert version.get_version() == {"version": "1.0.1", "build_date": "2026-07-13"}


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


def test_health_setup_needed_never_revealed_over_tunnel():
    with TestClient(main.app) as client:
        # A public-tunnel request carries CF-Connecting-IP; default-cred state
        # must never leak off-machine (it would advertise that admin/changeme works).
        body = client.get("/health", headers={"cf-connecting-ip": "1.2.3.4"}).json()
    assert body["setup_needed"] is False


def test_diagnostics_requires_auth_and_carries_no_secrets():
    from auth import create_access_token
    from config import get_settings

    with TestClient(main.app) as client:
        assert client.get("/diagnostics").status_code == 401
        headers = {"Authorization": f"Bearer {create_access_token(get_settings())}"}
        body = client.get("/diagnostics", headers=headers).json()
    assert "Jarvis" in body["text"] and "Brain:" in body["text"]
    # the dump is for pasting into a bug report — must never include secrets
    assert "JWT_SECRET" not in body["text"] and get_settings().jwt_secret not in body["text"]
