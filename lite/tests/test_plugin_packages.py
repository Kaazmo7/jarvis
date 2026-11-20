import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from lite.plugins import load_catalog
from lite.server import create_app
from lite.settings import Settings


class PluginPackageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.requests = []

    def client(self):
        def provider(request):
            self.requests.append(json.loads(request.content))
            return httpx.Response(200, json={"choices": [{"message": {"content": "Example reply"}}]})

        settings = Settings(home=self.home, api_key="test-only-key")
        with patch("lite.server.NvidiaKeyVault") as vault:
            vault.return_value.read.return_value = None
            app = create_app(settings, transport=httpx.MockTransport(provider))
        return TestClient(app, base_url="http://localhost:8001", client=("127.0.0.1", 40000))

    def create_note(self, client, title, content):
        response = client.post("/api/plugins/notes/entries", json={"title": title, "content": content})
        self.assertEqual(response.status_code, 201)
        return response.json()["entry"]

    def note_context(self, note):
        return {"id": note["id"], "version": note["version"]}

    def test_catalog_reads_manifest_without_executing_code(self):
        directory = self.home / "quick_text"
        directory.mkdir()
        (directory / "__init__.py").write_text("raise RuntimeError('Do not import this plugin')", encoding="utf-8")
        (directory / "manifest.json").write_text(json.dumps({
            "id": "quick-text", "name": "Quick Text", "description": "Save local text.", "kind": "entries",
            "entry_label": "snippet", "entries_label": "snippets", "content_label": "Text",
        }), encoding="utf-8")
        catalog = load_catalog(self.home)
        self.assertEqual(set(catalog), {"quick-text"})
        self.assertEqual(catalog["quick-text"].entries_label, "snippets")

    def test_preview_search_is_local_and_matches_note_titles(self):
        with self.client() as client:
            self.assertEqual(client.post("/api/plugins/notes/search", json={"query": ""}).status_code, 409)
            client.put("/api/plugins/notes", json={"enabled": True})
            note = self.create_note(client, "Straße", "Relevant note")
            other = self.create_note(client, "Another title", "Straße in the content only")
            matching = client.post("/api/plugins/notes/search", json={"query": "STRASSE"})
            self.assertEqual(matching.json()["entries"], [note])
            recent = client.post("/api/plugins/notes/search", json={"query": "   "})
            self.assertEqual({entry["id"] for entry in recent.json()["entries"]}, {note["id"], other["id"]})
        self.assertEqual(self.requests, [])

    def test_approved_note_is_only_in_one_provider_request(self):
        with self.client() as client:
            client.put("/api/plugins/notes", json={"enabled": True})
            note = self.create_note(client, "Packing checklist", "Bring a spare battery")
            approved = client.post("/api/chat", json={
                "message": "What should I bring?", "note_context": self.note_context(note),
            })
            self.assertEqual(approved.status_code, 200)
            payload = approved.json()
            self.assertEqual(payload["messages"][0]["content"], "What should I bring?")
            self.assertNotIn(note["content"], approved.text)

            follow_up = client.post("/api/chat", json={
                "conversation_id": payload["conversation"]["id"], "message": "Anything else?",
            })
            self.assertEqual(follow_up.status_code, 200)

        first = self.requests[0]["messages"]
        self.assertEqual(len(first), 1)
        self.assertEqual(first[0]["role"], "user")
        reference = json.loads(first[0]["content"].partition("\n")[2])
        self.assertEqual(reference, {
            "question": "What should I bring?",
            "local_note": {"title": note["title"], "content": note["content"]},
        })
        self.assertEqual(self.requests[1]["messages"], [
            {"role": "user", "content": "What should I bring?"},
            {"role": "assistant", "content": "Example reply"},
            {"role": "user", "content": "Anything else?"},
        ])

    def test_changed_deleted_and_disabled_notes_require_new_preview(self):
        with self.client() as client:
            client.put("/api/plugins/notes", json={"enabled": True})
            note = self.create_note(client, "Before", "Private old text")
            path = "/api/plugins/notes/entries/" + note["id"]
            latest = client.put(path, json={"title": "After", "content": "Private new text"}).json()["entry"]
            stale = client.post("/api/chat", json={"message": "Use this note", "note_context": self.note_context(note)})
            self.assertEqual(stale.status_code, 409)

            client.put("/api/plugins/notes", json={"enabled": False})
            disabled = client.post("/api/chat", json={"message": "Use this note", "note_context": self.note_context(latest)})
            self.assertEqual(disabled.status_code, 409)

            client.put("/api/plugins/notes", json={"enabled": True})
            client.delete(path)
            deleted = client.post("/api/chat", json={"message": "Use this note", "note_context": self.note_context(latest)})
            self.assertEqual(deleted.status_code, 409)
            self.assertEqual(client.get("/api/conversations").json()["conversations"], [])
        self.assertEqual(self.requests, [])
