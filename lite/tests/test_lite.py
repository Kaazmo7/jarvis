import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from lite.history import ConversationChanged, History
from lite.server import create_app
from lite.settings import DEFAULT_MODEL, Settings

SETTINGS_ENDPOINT = "/api/settings/nvidia-key"
LOCAL_ORIGIN = {"Origin": "http://localhost:8001"}


class TestVault:
    def __init__(self):
        self.key = None
        self.fail_write = False

    def read(self):
        return self.key

    def write(self, key):
        if self.fail_write:
            raise RuntimeError("Synthetic keyring failure")
        self.key = key


class LiteTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.requests = []
        self.provider_status = 200
        self.expected_key = "test-only-key"
        self.vault = TestVault()

    def provider(self, request):
        assert str(request.url) == "https://integrate.api.nvidia.com/v1/chat/completions"
        assert request.headers["Authorization"] == f"Bearer {self.expected_key}"
        body = json.loads(request.content)
        self.requests.append(body)
        if self.provider_status != 200:
            return httpx.Response(self.provider_status, json={"detail": "provider detail is private"})
        return httpx.Response(200, json={"choices": [{"message": {
            "content": "Reply to " + body["messages"][-1]["content"],
        }}]})

    def client(self, transport=None, **overrides):
        config = Settings(home=self.home, **overrides)
        with patch("lite.server.NvidiaKeyVault", return_value=self.vault):
            app = create_app(config, transport=httpx.MockTransport(transport or self.provider))
        return TestClient(app, base_url="http://localhost:8001", client=("127.0.0.1", 40000))

    def test_chat_uses_nvidia_and_reopens_persistent_history(self):
        with self.client(api_key="test-only-key") as client:
            self.assertIn("Jarvis Lite", client.get("/").text)
            self.assertEqual(client.get("/assets/chat.js").status_code, 200)
            self.assertEqual(client.get("/api/status").json(), {
                "profile": "lite", "model": DEFAULT_MODEL, "configured": True, "voice": False,
                "key_source": "environment",
            })
            first = client.post("/api/chat", json={"message": "  First turn  "}).json()
            conversation_id = first["conversation"]["id"]
            second = client.post("/api/chat", json={"conversation_id": conversation_id, "message": "Second turn"})
            self.assertEqual(second.status_code, 200)
            self.assertEqual(second.json()["conversation"]["id"], conversation_id)
            self.assertEqual(len(second.json()["messages"]), 4)
        self.assertEqual(self.requests[1]["model"], DEFAULT_MODEL)
        self.assertFalse(self.requests[1]["stream"])
        self.assertNotIn("tools", self.requests[1])
        self.assertEqual(self.requests[1]["messages"], [
            {"role": "user", "content": "First turn"},
            {"role": "assistant", "content": "Reply to First turn"},
            {"role": "user", "content": "Second turn"},
        ])
        with self.client() as reopened:
            history = reopened.get("/api/conversations").json()["conversations"]
            self.assertEqual(history[0]["title"], "First turn")
            messages = reopened.get("/api/conversations/" + conversation_id).json()["messages"]
            self.assertEqual([message["role"] for message in messages], ["user", "assistant", "user", "assistant"])
            self.assertEqual(messages[-1]["content"], "Reply to Second turn")

    def test_rejected_turns_leave_existing_history_intact(self):
        with self.client(api_key="test-only-key") as client:
            original = client.post("/api/chat", json={"message": "Saved"}).json()
            conversation_id = original["conversation"]["id"]
            self.provider_status = 429
            failed = client.post("/api/chat", json={"conversation_id": conversation_id, "message": "Keep my draft"})
            self.assertEqual(failed.status_code, 429)
            self.assertNotIn("provider detail is private", failed.text)
            loaded = client.get("/api/conversations/" + conversation_id).json()
            self.assertEqual(loaded["messages"], original["messages"])
            missing = client.post("/api/chat", json={"conversation_id": str(uuid4()), "message": "Missing"})
            self.assertEqual(missing.status_code, 404)
            self.assertEqual(len(self.requests), 2)

    def test_no_key_preserves_history_access_without_calling_nvidia(self):
        with self.client() as client:
            self.assertFalse(client.get("/api/status").json()["configured"])
            self.assertEqual(client.post("/api/chat", json={"message": "Hello"}).status_code, 503)
            self.assertEqual(client.get("/api/conversations").json(), {"conversations": []})
            self.assertEqual(client.get("/auth/login").status_code, 404)
        self.assertEqual(self.requests, [])

    def test_voice_is_optional_and_transcribes_to_a_draft(self):
        headers = {"Content-Type": "audio/webm;codecs=opus"}
        with self.client() as client:
            self.assertEqual(client.post("/api/transcribe", content=b"audio", headers=headers).status_code, 404)
        with (
            patch("lite.server.find_spec", return_value=object()),
            patch("lite.server.voice.transcribe", return_value="Editable text") as recognize,
            self.client(voice_enabled=True) as client,
        ):
            self.assertTrue(client.get("/api/status").json()["voice"])
            result = client.post("/api/transcribe", content=b"audio", headers=headers)
            self.assertEqual(result.json(), {"text": "Editable text"})
            recognize.assert_called_once_with(b"audio")
            self.assertEqual(client.get("/api/conversations").json(), {"conversations": []})
            with patch("lite.server.MAX_AUDIO_BYTES", 2):
                oversized = client.post("/api/transcribe", content=b"audio", headers=headers)
            self.assertEqual(oversized.status_code, 413)
        self.assertEqual(self.requests, [])

    def test_cross_origin_browser_cannot_read_history_or_send(self):
        with self.client(api_key="test-only-key") as client:
            headers = {"Origin": "https://other.example"}
            self.assertEqual(client.get("/api/conversations", headers=headers).status_code, 403)
            self.assertEqual(client.post("/api/chat", headers=headers, json={"message": "Hello"}).status_code, 403)
            self.assertEqual(client.get("/api/status", headers={"Host": "other.example"}).status_code, 400)
        self.assertEqual(self.requests, [])

    def test_saved_key_is_used_immediately_and_after_restart(self):
        replacement = "nvapi-synthetic-replacement"
        with self.client(api_key="environment-fallback") as client:
            self.assertEqual(client.get("/api/status").json()["key_source"], "environment")
            saved = client.put(SETTINGS_ENDPOINT, json={"api_key": f" {replacement} "}, headers=LOCAL_ORIGIN)
            self.assertEqual(saved.status_code, 200)
            self.assertEqual(saved.json(), {"configured": True, "key_source": "settings"})
            self.assertNotIn(replacement, saved.text)
            self.assertEqual(self.vault.key, replacement)
            self.expected_key = replacement
            self.assertEqual(client.post("/api/chat", json={"message": "Immediately"}).status_code, 200)
        with self.client(api_key="environment-fallback") as restarted:
            status = restarted.get("/api/status")
            self.assertNotIn(replacement, status.text)
            self.assertEqual(status.json()["key_source"], "settings")
            self.assertEqual(restarted.post("/api/chat", json={"message": "After restart"}).status_code, 200)

    def test_rejected_key_updates_do_not_echo_or_replace_a_saved_key(self):
        self.vault.key = self.expected_key
        bad_key = "synthetic invalid secret"
        with self.client() as client:
            rejected = client.put(SETTINGS_ENDPOINT, json={"api_key": bad_key}, headers=LOCAL_ORIGIN)
            self.assertEqual(rejected.status_code, 422)
            self.assertNotIn(bad_key, rejected.text)
            rejected = client.put(SETTINGS_ENDPOINT, json={"api_key": {"value": bad_key}}, headers=LOCAL_ORIGIN)
            self.assertEqual(rejected.status_code, 422)
            self.assertNotIn(bad_key, rejected.text)
            self.assertEqual(client.put(
                SETTINGS_ENDPOINT, json={"api_key": "replacement"}, headers={"Origin": "https://other.example"},
            ).status_code, 403)
            self.assertEqual(client.put(SETTINGS_ENDPOINT, json={"api_key": "replacement"}).status_code, 403)
            self.vault.fail_write = True
            failed = client.put(SETTINGS_ENDPOINT, json={"api_key": "replacement"}, headers=LOCAL_ORIGIN)
            self.assertEqual(failed.status_code, 503)
            self.assertNotIn("Synthetic keyring failure", failed.text)
            self.assertEqual(self.vault.key, self.expected_key)
            self.assertEqual(client.post("/api/chat", json={"message": "Still using saved key"}).status_code, 200)

    def test_saved_key_authenticates_both_nvidia_request_and_poll(self):
        request_id = uuid4()
        calls = []

        def pollable(request):
            calls.append((request.method, request.url.path, request.headers["Authorization"]))
            if request.method == "POST":
                return httpx.Response(202, headers={"NVCF-REQID": str(request_id)})
            return httpx.Response(200, json={"choices": [{"message": {"content": "Ready"}}]})

        with self.client(transport=pollable) as client:
            self.assertEqual(client.get("/api/status").json()["key_source"], "none")
            self.assertEqual(client.put(
                SETTINGS_ENDPOINT, json={"api_key": "saved-poll-key"}, headers=LOCAL_ORIGIN,
            ).status_code, 200)
            self.assertEqual(client.post("/api/chat", json={"message": "Wait for NVIDIA"}).status_code, 200)
        self.assertEqual(calls, [
            ("POST", "/v1/chat/completions", "Bearer saved-poll-key"),
            ("GET", f"/v1/status/{request_id}", "Bearer saved-poll-key"),
        ])

    def test_plugin_endpoints_are_opt_in_and_persist_local_entries(self):
        with self.client() as client:
            catalog = client.get("/api/plugins").json()["plugins"]
            self.assertEqual({plugin["id"] for plugin in catalog}, {"notes", "templates", "google-workspace"})
            self.assertTrue(all(not plugin["enabled"] for plugin in catalog))
            self.assertEqual(client.get("/api/plugins/notes/entries").status_code, 409)
            self.assertEqual(client.put("/api/plugins/missing", json={"enabled": True}).status_code, 404)
            self.assertEqual(client.put("/api/plugins/notes", json={"enabled": True}, headers={
                "Origin": "https://other.example",
            }).status_code, 403)
            self.assertTrue(client.put("/api/plugins/notes", json={"enabled": True}).json()["plugin"]["enabled"])
            self.assertEqual(client.post("/api/plugins/notes/entries", json={
                "title": "   ", "content": "Local text",
            }).status_code, 422)
            created = client.post("/api/plugins/notes/entries", json={
                "title": " Reminder ", "content": " Local text ",
            })
            self.assertEqual(created.status_code, 201)
            entry = created.json()["entry"]
            self.assertEqual((entry["title"], entry["content"]), ("Reminder", "Local text"))
            self.assertFalse(client.put("/api/plugins/notes", json={"enabled": False}).json()["plugin"]["enabled"])
            self.assertEqual(client.get("/api/plugins/notes/entries").status_code, 409)
        with self.client() as reopened:
            reopened.put("/api/plugins/notes", json={"enabled": True})
            self.assertEqual(reopened.get("/api/plugins/notes/entries").json()["entries"], [entry])
            self.assertEqual(reopened.get("/api/conversations").json()["conversations"], [])
        self.assertEqual(self.requests, [])

    def test_storage_rejects_an_outdated_turn_without_partial_writes(self):
        history = History(self.home / "history.sqlite3")
        history.initialize()
        conversation, initial = history.record_turn(None, None, "Start", "First reply")
        conversation_id = conversation["id"]
        history.record_turn(conversation_id, initial[-1]["id"], "New", "New reply")
        with self.assertRaises(ConversationChanged):
            history.record_turn(conversation_id, initial[-1]["id"], "Outdated", "Outdated reply")
        _, messages = history.read(conversation_id)
        self.assertEqual([message["content"] for message in messages], ["Start", "First reply", "New", "New reply"])
