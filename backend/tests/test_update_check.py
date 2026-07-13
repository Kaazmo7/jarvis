"""Milestone AQ (step 2) — update check.

Two halves: pure version-comparison logic, and check_once against a faked
manifest fetch (monkeypatched httpx). A dev build must never check, and a
failed/malformed fetch must never raise.
"""
import pytest
from fastapi.testclient import TestClient

import main
import update_check
import version
from config import get_settings


# --- compare_versions --------------------------------------------------------


@pytest.mark.parametrize(
    "current,latest,expected",
    [
        ("1.0.0", "1.0.1", "newer"),
        ("1.0.0", "1.1.0", "newer"),
        ("1.0.0", "2.0.0", "newer"),
        ("1.0.0", "1.0.0", "equal"),
        ("1.0", "1.0.0", "equal"),  # zero-padding
        ("1.0.1", "1.0.0", "older"),
        ("2.0.0", "1.9.9", "older"),
        ("dev", "1.0.0", "malformed"),
        ("1.0.0", "", "malformed"),
        ("1.0.0", "v1.0.1", "malformed"),  # non-numeric component
    ],
)
def test_compare_versions(current, latest, expected):
    assert update_check.compare_versions(current, latest) == expected


# --- check_once --------------------------------------------------------------


class _FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


class _FakeClient:
    def __init__(self, payload):
        self._payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, url):
        return _FakeResp(self._payload)


def _reset_state():
    update_check._state.update(available=False, latest=None, url=None, notes=None, checked_at=None)


def _patch_fetch(monkeypatch, payload):
    monkeypatch.setattr(update_check.httpx, "AsyncClient", lambda **kw: _FakeClient(payload))


@pytest.mark.asyncio
async def test_check_reports_newer(monkeypatch):
    _reset_state()
    monkeypatch.setattr(version, "get_version", lambda: {"version": "1.0.0", "build_date": None})
    _patch_fetch(monkeypatch, {"version": "1.2.0", "url": "https://example/dl", "notes": "n"})
    state = await update_check.check_once()
    assert state["available"] is True
    assert state["latest"] == "1.2.0"
    assert state["url"] == "https://example/dl"


@pytest.mark.asyncio
async def test_check_equal_is_not_available(monkeypatch):
    _reset_state()
    monkeypatch.setattr(version, "get_version", lambda: {"version": "1.0.0", "build_date": None})
    _patch_fetch(monkeypatch, {"version": "1.0.0"})
    state = await update_check.check_once()
    assert state["available"] is False
    assert state["latest"] == "1.0.0"


@pytest.mark.asyncio
async def test_dev_build_never_checks(monkeypatch):
    _reset_state()
    monkeypatch.setattr(version, "get_version", lambda: {"version": "dev", "build_date": None})

    # If it tried to fetch, this would blow up — proving the dev short-circuit.
    def _boom(**kw):
        raise AssertionError("dev build must not hit the network")

    monkeypatch.setattr(update_check.httpx, "AsyncClient", _boom)
    state = await update_check.check_once()
    assert state["available"] is False


@pytest.mark.asyncio
async def test_fetch_failure_never_raises(monkeypatch):
    _reset_state()
    monkeypatch.setattr(version, "get_version", lambda: {"version": "1.0.0", "build_date": None})

    class _Boom:
        async def __aenter__(self):
            raise RuntimeError("network down")

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(update_check.httpx, "AsyncClient", lambda **kw: _Boom())
    state = await update_check.check_once()  # must not raise
    assert state["available"] is False


@pytest.mark.asyncio
async def test_empty_manifest_url_skips(monkeypatch):
    _reset_state()
    monkeypatch.setattr(version, "get_version", lambda: {"version": "1.0.0", "build_date": None})
    get_settings.cache_clear()
    monkeypatch.setenv("UPDATE_MANIFEST_URL", "")

    def _boom(**kw):
        raise AssertionError("empty manifest url must not fetch")

    monkeypatch.setattr(update_check.httpx, "AsyncClient", _boom)
    state = await update_check.check_once()
    assert state["available"] is False
    get_settings.cache_clear()


# --- /health surface ---------------------------------------------------------


def test_health_carries_update_object():
    with TestClient(main.app) as client:
        body = client.get("/health").json()
    assert "update" in body
    assert set(body["update"]) == {"available", "latest", "url"}
