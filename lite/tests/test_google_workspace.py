import base64
import hashlib
import json
import time
import unittest
from email import policy
from email.parser import BytesParser
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from lite.plugin_packages.google_workspace import create_router, oauth


PREFIX = "/api/plugins/google-workspace"
CLIENT = oauth.ClientConfig("fake.apps.googleusercontent.com")


class FakeVault:
    def __init__(self):
        self.values = {}

    def get_password(self, service, key):
        return self.values.get((service, key))

    def set_password(self, service, key, value):
        self.values[service, key] = value

    def delete_password(self, service, key):
        del self.values[service, key]


def make_app(test, provider, is_enabled=lambda: True, config=CLIENT):
    urls = []
    vault = FakeVault()
    test.enterContext(patch.object(oauth, "_system_keyring", lambda: vault))
    test.enterContext(patch.object(oauth.webbrowser, "open", lambda url, *_: urls.append(url) or True))
    app = FastAPI()
    app.include_router(create_router(test.home, is_enabled, config=config, transport=httpx.MockTransport(provider)))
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

    def test_google_sign_in_and_list_views(self):
        calls = []
        challenge = None
        redirect = None

        def provider(request):
            calls.append((request.method, request.url.path))
            if request.url == oauth.TOKEN_URL:
                form = {key: value[0] for key, value in parse_qs(request.content.decode()).items()}
                assert form["client_id"] == CLIENT.client_id
                assert "client_secret" not in form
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
                    "id": "event-1", "etag": '"version-one"', "organizer": {"self": True},
                    "summary": "Conference", "start": {"date": "2026-11-20"}, "end": {"date": "2026-11-21"},
                    "location": "Office", "description": "A calendar description",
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
            status = client.get(PREFIX + "/connection")
            assert status.json() == {"configured": True, "connected": False, "state": "disconnected", "error": None}
            assert CLIENT.client_id not in status.text
            assert client.put(PREFIX + "/configuration", json={}).status_code == 404
            assert client.post(PREFIX + "/connect").json()["state"] == "connecting"

            url = urlsplit(urls[0])
            params = {key: value[0] for key, value in parse_qs(url.query).items()}
            redirect = params["redirect_uri"]
            challenge = params["code_challenge"]
            assert url.scheme == "https" and url.netloc == "accounts.google.com"
            assert params["code_challenge_method"] == "S256"
            assert set(params["scope"].split()) == oauth.SCOPES
            assert urlsplit(redirect).hostname == "127.0.0.1" and urlsplit(redirect).path == ""
            assert "client_secret" not in params
            assert "select_account" in params["prompt"].split()
            assert browser.get(redirect, params={"state": "wrong", "code": "forged-code"}).status_code == 400
            assert not calls
            returned = browser.get(redirect, params={"state": params["state"], "code": "authorized-code"})
            assert returned.status_code == 200 and "authorized-code" not in returned.text
            assert returned.headers["cache-control"] == "no-store"
            assert wait_for_status(client, "connected")["connected"] is True

            assert client.get(PREFIX + "/calendar").json() == {"events": [{
                "id": "event-1", "etag": '"version-one"', "description": "A calendar description",
                "title": "Conference", "start": "2026-11-20", "end": "2026-11-21", "all_day": True, "location": "Office", "editable": True,
            }]}
            assert client.get(PREFIX + "/inbox").json() == {"messages": [{
                "id": "message-1", "subject": "Meeting", "from": "Sender", "date": "Thu, 19 Nov 2026 12:00:00 +0000",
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
            assert client.post(PREFIX + "/connect").status_code == 200
            params = parse_qs(urlsplit(urls[0]).query)
            reply = browser.get(params["redirect_uri"][0], params={"state": params["state"][0], "code": "returned"})
            assert reply.status_code == 200
            status = wait_for_status(client, "error")
            assert not status["connected"] and "requested Gmail and Calendar" in status["error"]
            assert "partial-grant" not in vault.values.values()
            assert client.get(PREFIX + "/calendar").status_code == 409
            assert calls == [oauth.TOKEN_URL]


    def test_disabled_connector_does_not_start_authorization(self):
        def unexpected(_request):
            raise AssertionError("Disabled connector must never contact Google")

        app, urls, _ = make_app(self, unexpected, is_enabled=lambda: False)
        with TestClient(app) as client:
            assert client.post(PREFIX + "/connect").status_code == 409
            assert client.get(PREFIX + "/calendar").status_code == 409
            assert not urls

    def test_unconfigured_build_cannot_begin_google_sign_in(self):
        def unexpected(_request):
            raise AssertionError("An unconfigured build must never contact Google")

        app, urls, vault = make_app(self, unexpected, config=None)
        with TestClient(app) as client:
            assert client.get(PREFIX + "/connection").json()["state"] == "unconfigured"
            assert client.post(PREFIX + "/connect").status_code == 409
            assert not urls and not vault.values

    def test_build_client_id_loads_without_account_credentials(self):
        registration = self.home / "app-client-id.txt"
        with patch.object(oauth, "APP_CLIENT_ID", registration):
            self.assertIsNone(oauth.app_client())
            registration.write_text(CLIENT.client_id + "\n", encoding="ascii")
            self.assertEqual(oauth.app_client(), CLIENT)
            registration.write_text(CLIENT.client_id + "\nGOCSPX-test-secret\n", encoding="ascii")
            self.assertEqual(oauth.app_client(), oauth.ClientConfig(CLIENT.client_id, "GOCSPX-test-secret"))
            explicit = oauth.ClientConfig("override.apps.googleusercontent.com")
            self.assertEqual(oauth.app_client(explicit.client_id), explicit)

    def test_expired_refresh_does_not_remove_a_newer_google_connection(self):
        def provider(request):
            if request.url == oauth.TOKEN_URL:
                if parse_qs(request.content.decode())["refresh_token"] == ["original-token"]:
                    saved.save_refresh_token("replacement-token")
                    return httpx.Response(400, json={"error": "invalid_grant"})
                return httpx.Response(200, json={"access_token": "test-access"})
            return httpx.Response(200, json={"messages": []})

        app, _, _ = make_app(self, provider)
        saved = oauth.WorkspaceVault(self.home, CLIENT.client_id)
        saved.save_refresh_token("original-token")
        with TestClient(app) as client:
            self.assertEqual(client.get(PREFIX + "/inbox").status_code, 409)
            self.assertEqual(saved.refresh_token(), "replacement-token")
            self.assertEqual(client.get(PREFIX + "/inbox").json(), {"messages": []})
            self.assertEqual(client.get(PREFIX + "/connection").json()["state"], "connected")

    def test_mail_preview_only_sends_the_exact_approved_draft_once(self):
        writes = []

        def provider(request):
            if request.url == oauth.TOKEN_URL:
                return httpx.Response(200, json={"access_token": "test-access"})
            if request.method == "GET" and request.url.path.endswith("/profile"):
                return httpx.Response(200, json={"emailAddress": "sender@example.test"})
            self.assertTrue(request.url.path.endswith("/messages/send"))
            writes.append(json.loads(request.content))
            return httpx.Response(200, json={"id": "sent-mail"})

        app, _, _ = make_app(self, provider)
        oauth.WorkspaceVault(self.home, CLIENT.client_id).save_refresh_token("test-grant")
        origin = {"Origin": "http://testserver"}
        draft = {"to": "friend@example.test", "subject": "Test subject", "body": "Only this exact draft"}
        with TestClient(app) as client:
            self.assertEqual(client.post(PREFIX + "/mail/preview", json=draft).status_code, 403)
            response = client.post(PREFIX + "/mail/preview", json=draft, headers=origin)
            self.assertEqual(response.status_code, 200)
            preview = response.json()
            self.assertEqual(preview["preview"], {**draft, "from": "sender@example.test", "reply_to_id": None})
            proof = {"token": preview["confirmation_token"]}
            self.assertEqual(client.post(PREFIX + "/actions/confirm", json={**proof, "body": "Altered"}, headers=origin).status_code, 422)
            self.assertEqual(writes, [])
            self.assertEqual(client.post(PREFIX + "/actions/confirm", json=proof, headers=origin).status_code, 200)
            self.assertEqual(client.post(PREFIX + "/actions/confirm", json=proof, headers=origin).status_code, 409)
        self.assertEqual(len(writes), 1)
        mail = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(writes[0]["raw"]))
        self.assertEqual(str(mail["From"]), "sender@example.test")
        self.assertEqual(str(mail["To"]), draft["to"])
        self.assertEqual(str(mail["Subject"]), draft["subject"])
        self.assertEqual(mail.get_content().strip(), draft["body"])

    def test_calendar_confirmation_checks_connection_and_only_patches_changed_fields(self):
        writes = []
        existing = {
            "etag": '"original"', "organizer": {"self": True}, "summary": "Old title",
            "start": {"dateTime": "2027-01-02T10:00:00-05:00", "timeZone": "America/New_York"},
            "end": {"dateTime": "2027-01-02T11:00:00-05:00", "timeZone": "America/New_York"},
            "description": "Preserve this description", "location": "Office",
        }

        def provider(request):
            if request.url == oauth.TOKEN_URL:
                return httpx.Response(200, json={"access_token": "test-access"})
            self.assertTrue(request.url.path.endswith("/primary/events/event-1"))
            if request.method == "GET":
                return httpx.Response(200, json=existing)
            writes.append((request.method, request.headers.get("If-Match"), request.url.params.get("sendUpdates"), json.loads(request.content)))
            return httpx.Response(200, json={"id": "event-1"})

        app, _, _ = make_app(self, provider)
        saved = oauth.WorkspaceVault(self.home, CLIENT.client_id)
        saved.save_refresh_token("original-grant")
        origin = {"Origin": "http://testserver"}
        draft = {
            "operation": "edit", "event_id": "event-1", "etag": existing["etag"], "title": "New title",
            "start": "2027-01-02T15:00:00Z", "end": "2027-01-02T16:00:00Z",
            "description": existing["description"], "location": existing["location"],
        }
        with TestClient(app) as client:
            first = client.post(PREFIX + "/calendar/preview", json=draft, headers=origin).json()
            saved.save_refresh_token("new-grant")
            rejected = client.post(PREFIX + "/actions/confirm", json={"token": first["confirmation_token"]}, headers=origin)
            self.assertEqual(rejected.status_code, 409)
            reviewed = client.post(PREFIX + "/calendar/preview", json=draft, headers=origin).json()
            self.assertEqual(reviewed["preview"]["changed_fields"], ["summary"])
            self.assertEqual(writes, [])
            confirmed = client.post(PREFIX + "/actions/confirm", json={"token": reviewed["confirmation_token"]}, headers=origin)
            self.assertEqual(confirmed.status_code, 200)
        self.assertEqual(writes, [("PATCH", existing["etag"], "none", {"summary": "New title"})])


class GoogleMentionTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.body = "Dinner moved to 7pm."

    def provider(self, request):
        path = request.url.path
        if request.url == oauth.TOKEN_URL:
            return httpx.Response(200, json={"access_token": "test-access"})
        if path.endswith("/profile"):
            return httpx.Response(200, json={"emailAddress": "me@example.com"})
        if path.endswith("/messages/send") or request.method != "GET":
            raise AssertionError("Drafting must never write to Google")
        if path.endswith("/messages"):
            self.list_params = dict(request.url.params)
            return httpx.Response(200, json={"messages": [{"id": "msg1"}]})
        if path.endswith("/messages/msg1"):
            data = base64.urlsafe_b64encode(self.body.encode()).decode().rstrip("=")
            return httpx.Response(200, json={"id": "msg1", "threadId": "t1", "internalDate": "0", "payload": {
                "mimeType": "text/plain", "body": {"data": data},
                "headers": [{"name": "Subject", "value": "Plans"}, {"name": "From", "value": "pat@example.com"}],
            }})
        if path.endswith("/events"):
            return httpx.Response(200, json={"items": [{
                "id": "ev1", "etag": '"1"', "summary": "Dentist", "status": "confirmed",
                "start": {"dateTime": "2026-12-01T09:00:00Z"}, "end": {"dateTime": "2026-12-01T10:00:00Z"},
            }]})
        raise AssertionError(f"Unexpected request {request.url}")

    def connected_router(self):
        vault = FakeVault()
        self.enterContext(patch.object(oauth, "_system_keyring", lambda: vault))
        router = create_router(self.home, lambda: True, config=CLIENT, transport=httpx.MockTransport(self.provider))
        oauth.WorkspaceVault(self.home, CLIENT.client_id).save_refresh_token("refresh")
        app = FastAPI()
        app.include_router(router)
        return app, router

    def test_gmail_search_previews_full_message_and_binds_the_version(self):
        app, router = self.connected_router()
        with TestClient(app) as client:
            entries = client.post(PREFIX + "/mentions/gmail/search", json={"query": "from:pat"}).json()["entries"]
            self.assertEqual(self.list_params["q"], "from:pat")
            [entry] = entries
            self.assertEqual(entry["title"], "Plans")
            self.assertIn("From: pat@example.com", entry["content"])
            self.assertIn(self.body, entry["content"])

            approve = router.context_sources["gmail"]
            self.assertEqual(client.portal.call(approve, "gmail", "msg1", entry["version"]), entry)
            self.body = "Dinner cancelled."
            self.assertIsNone(client.portal.call(approve, "gmail", "msg1", entry["version"]))
            self.assertIsNone(client.portal.call(approve, "gmail", "../x", entry["version"]))

    def test_calendar_search_and_unknown_source(self):
        app, _ = self.connected_router()
        with TestClient(app) as client:
            [entry] = client.post(PREFIX + "/mentions/calendar/search", json={"query": ""}).json()["entries"]
            self.assertEqual(entry["title"], "Dentist")
            self.assertTrue(entry["content"].startswith("When: 2026-12-01T09:00:00Z to"))
            self.assertEqual(client.post(PREFIX + "/mentions/drive/search", json={"query": ""}).status_code, 404)

    def test_chat_tools_only_while_connected_and_return_trimmed_results(self):
        self.body = "x" * 9000
        app, router = self.connected_router()
        with TestClient(app) as client:
            tools = client.portal.call(router.chat_tools)
            self.assertEqual(set(tools), {"search_gmail", "search_calendar", "draft_email", "draft_calendar_event"})
            result, label, proposal = client.portal.call(tools["search_gmail"][1], {"query": "from:pat"})
            self.assertIsNone(proposal)
            [item] = json.loads(result)
            self.assertEqual(label, "Gmail (1 email)")
            self.assertLessEqual(len(item["content"]), 4000)
            oauth.WorkspaceVault(self.home, CLIENT.client_id).clear_refresh_token()
            self.assertEqual(client.portal.call(router.chat_tools), {})

    def test_chat_drafts_stage_a_confirmation_without_writing(self):
        app, router = self.connected_router()
        with TestClient(app) as client:
            tools = client.portal.call(router.chat_tools)
            draft = {"to": "pat@example.com", "subject": "Hi", "body": "See you at 7."}
            result, label, proposal = client.portal.call(tools["draft_email"][1], draft)
            self.assertIsNone(label)
            self.assertEqual(proposal["action"], "send_mail")
            self.assertEqual(proposal["preview"]["from"], "me@example.com")
            # The model sees the preview but never the token that would send it.
            self.assertNotIn(proposal["confirmation_token"], result)
            self.assertIn("awaiting_user_review", result)

            event = {"title": "Dentist", "start": "2026-12-01T09:00:00-05:00", "end": "2026-12-01T10:00:00-05:00"}
            _, _, proposal = client.portal.call(tools["draft_calendar_event"][1], event)
            self.assertEqual(proposal["action"], "create_event")

            for bad in ({"to": "pat@example.com"}, {**draft, "bcc": "x@example.com"}):
                result, _, proposal = client.portal.call(tools["draft_email"][1], bad)
                self.assertIsNone(proposal)
                self.assertIn("Invalid draft", result)
            backwards = {**event, "end": "2026-12-01T08:00:00-05:00"}
            with self.assertRaises(oauth.ConnectorError):
                client.portal.call(tools["draft_calendar_event"][1], backwards)
