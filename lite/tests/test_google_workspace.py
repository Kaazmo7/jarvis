import base64
import hashlib
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from lite.plugin_packages.google_workspace import create_router, oauth


PREFIX = "/api/plugins/google-workspace"
ORIGIN = {"Origin": "http://testserver"}
CLIENT = {"installed": {"client_id": "fake.apps.googleusercontent.com", "client_secret": "synthetic-config"}}


class FakeVault:
    def __init__(self):
        self.values = {}

    def get_password(self, service, key):
        return self.values.get((service, key))

    def set_password(self, service, key, value):
        self.values[service, key] = value

    def delete_password(self, service, key):
        del self.values[service, key]


def make_app(test, provider, is_enabled=lambda: True):
    urls = []
    vault = FakeVault()
    test.enterContext(patch.object(oauth, "_system_keyring", lambda: vault))
    test.enterContext(patch.object(oauth.webbrowser, "open", lambda url, *_: urls.append(url) or True))
    app = FastAPI()
    app.include_router(create_router(test.home, is_enabled, transport=httpx.MockTransport(provider)))
    return app, urls, vault


def wait_for_status(client, expected):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        response = client.get(PREFIX + "/connection")
        response.raise_for_status()
        data = response.json()
        if data["state"] == expected:
            return data
        time.sleep(0.02)
    raise AssertionError(f"Expected {expected}, got {data['state']}")


class GoogleWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))

    def test_google_sign_in_and_read_only_previews(self):
        calls = []
        challenge = None
        redirect = None

        def provider(request):
            calls.append((request.method, request.url.path))
            if request.url == oauth.TOKEN_URL:
                form = {key: value[0] for key, value in parse_qs(request.content.decode()).items()}
                assert form["client_id"] == CLIENT["installed"]["client_id"]
                assert form["client_secret"] == "synthetic-config"
                if form["grant_type"] == "authorization_code":
                    verifier = form["code_verifier"].encode()
                    assert base64.urlsafe_b64encode(hashlib.sha256(verifier).digest()).decode().rstrip("=") == challenge
                    assert form["redirect_uri"] == redirect
                    assert form["code"] == "authorized-code"
                    return httpx.Response(200, json={
                        "scope": " ".join(oauth.SCOPES), "refresh_token": "synthetic-refresh",
                    })
                assert form["grant_type"] == "refresh_token"
                assert form["refresh_token"] == "synthetic-refresh"
                return httpx.Response(200, json={"access_token": "synthetic-access"})
            if request.url == oauth.REVOKE_URL:
                assert parse_qs(request.content.decode()) == {"token": ["synthetic-refresh"]}
                return httpx.Response(200)
            assert request.method == "GET"
            assert request.headers["authorization"] == "Bearer synthetic-access"
            path = request.url.path
            if path.endswith("/primary/events"):
                assert request.url.params["orderBy"] == "startTime"
                assert request.url.params["singleEvents"] == "true"
                assert request.url.params["maxResults"] == "10"
                return httpx.Response(200, json={"items": [{
                    "summary": "Conference", "start": {"date": "2026-11-20"}, "end": {"date": "2026-11-21"},
                    "location": "Office", "description": "Do not send this description",
                }]})
            if path.endswith("/messages"):
                assert request.url.params["labelIds"] == "INBOX"
                assert "q" not in request.url.params
                return httpx.Response(200, json={"messages": [{"id": "message-1"}, {"id": "removed"}]})
            if path.endswith("/removed"):
                return httpx.Response(404)
            assert path.endswith("/message-1")
            assert request.url.params["format"] == "metadata"
            assert request.url.params.get_list("metadataHeaders") == ["From", "Subject", "Date"]
            return httpx.Response(200, json={"snippet": "Do not send this body", "payload": {"headers": [
                {"name": "From", "value": "Sender"}, {"name": "Subject", "value": "Meeting"},
                {"name": "Date", "value": "Thu, 19 Nov 2026 12:00:00 +0000"},
            ]}})

        app, urls, vault = make_app(self, provider)
        with TestClient(app) as client, httpx.Client(trust_env=False) as browser:
            assert client.get(PREFIX + "/connection").json()["state"] == "unconfigured"
            assert client.put(PREFIX + "/configuration", json=CLIENT).status_code == 403
            malformed = client.put(PREFIX + "/configuration", headers=ORIGIN, json={"web": CLIENT["installed"]})
            assert malformed.status_code == 422 and "synthetic-config" not in malformed.text
            configured = client.put(PREFIX + "/configuration", headers=ORIGIN, json=CLIENT)
            assert configured.json() == {"configured": True, "connected": False, "state": "disconnected", "error": None}
            assert "synthetic-config" not in configured.text
            assert client.post(PREFIX + "/connect").json()["state"] == "connecting"

            url = urlsplit(urls[0])
            params = {key: value[0] for key, value in parse_qs(url.query).items()}
            redirect = params["redirect_uri"]
            challenge = params["code_challenge"]
            assert url.scheme == "https" and url.netloc == "accounts.google.com"
            assert params["code_challenge_method"] == "S256"
            assert set(params["scope"].split()) == oauth.SCOPES
            assert urlsplit(redirect).hostname == "127.0.0.1" and urlsplit(redirect).path == ""
            assert "synthetic-config" not in urls[0]
            assert browser.get(redirect, params={"state": "wrong", "code": "forged-code"}).status_code == 400
            assert not calls
            returned = browser.get(redirect, params={"state": params["state"], "code": "authorized-code"})
            assert returned.status_code == 200 and "authorized-code" not in returned.text
            assert returned.headers["cache-control"] == "no-store"
            assert wait_for_status(client, "connected")["connected"] is True

            assert client.get(PREFIX + "/calendar").json() == {"events": [{
                "title": "Conference", "start": "2026-11-20", "end": "2026-11-21", "all_day": True, "location": "Office",
            }]}
            assert client.get(PREFIX + "/inbox").json() == {"messages": [{
                "subject": "Meeting", "from": "Sender", "date": "Thu, 19 Nov 2026 12:00:00 +0000",
            }]}
            assert client.post(PREFIX + "/disconnect").json()["state"] == "disconnected"
            assert client.get(PREFIX + "/inbox").status_code == 409
            assert ("POST", "/revoke") in calls
            assert "synthetic-refresh" not in vault.values.values()


    def test_partial_google_consent_never_connects_or_saves_token(self):
        calls = []

        def provider(request):
            calls.append(request.url)
            return httpx.Response(200, json={"scope": sorted(oauth.SCOPES)[0], "refresh_token": "partial-grant"})

        app, urls, vault = make_app(self, provider)
        with TestClient(app) as client, httpx.Client(trust_env=False) as browser:
            assert client.put(PREFIX + "/configuration", headers=ORIGIN, json=CLIENT).status_code == 200
            assert client.post(PREFIX + "/connect").status_code == 200
            params = parse_qs(urlsplit(urls[0]).query)
            reply = browser.get(params["redirect_uri"][0], params={"state": params["state"][0], "code": "returned"})
            assert reply.status_code == 200
            status = wait_for_status(client, "error")
            assert not status["connected"] and "both" in status["error"]
            assert "partial-grant" not in vault.values.values()
            assert client.get(PREFIX + "/calendar").status_code == 409
            assert calls == [oauth.TOKEN_URL]


    def test_disabled_connector_does_not_start_authorization(self):
        def unexpected(_request):
            raise AssertionError("Disabled connector must never contact Google")

        app, urls, _ = make_app(self, unexpected, is_enabled=lambda: False)
        with TestClient(app) as client:
            assert client.put(PREFIX + "/configuration", headers=ORIGIN, json=CLIENT).status_code == 409
            assert client.post(PREFIX + "/connect").status_code == 409
            assert client.get(PREFIX + "/calendar").status_code == 409
            assert not urls
