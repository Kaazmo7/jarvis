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

    def test_file_attachment_shares_only_the_approved_excerpt_for_one_turn(self):
        attachment = {"title": "docs/guide.md", "content": "Unique excerpt from the selected file."}
        with self.client() as client:
            body = {"message": "Summarize the guide", "file_context": attachment}
            self.assertEqual(client.post("/api/chat", json={
                **body, "context": {"source": "notes", "id": "example", "version": "0" * 64},
            }).status_code, 422)
            self.assertEqual(self.requests, [])
            result = client.post("/api/chat", json=body).json()
            sent = self.requests[0]["messages"][-1]["content"]
            self.assertEqual(json.loads(sent.split("\n", 1)[1])["attached_file"], attachment)
            self.assertNotIn(attachment["content"], json.dumps(result["messages"]))
            client.post("/api/chat", json={
                "conversation_id": result["conversation"]["id"], "message": "Follow up",
            }).raise_for_status()
            self.assertNotIn(attachment["content"], json.dumps(self.requests[1]))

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
        self.assertEqual(self.requests[1]["messages"][1:], [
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


class ConnectorContextTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.requests = []
        self.current = {"id": "msg1", "version": "a" * 64, "title": "Plans", "content": "Dinner at 7."}
        self.tools = {}
        self.tool_calls = []

    async def chat_tools(self):
        return self.tools

    def client(self):
        from fastapi import APIRouter

        async def approve(source, item_id, version):
            return self.current if (item_id, version) == (self.current["id"], self.current["version"]) else None

        def fake_router(*_args, **_kwargs):
            router = APIRouter()
            router.context_sources = {"gmail": approve}
            router.chat_tools = self.chat_tools
            return router

        def provider(request):
            body = json.loads(request.content)
            self.requests.append(body)
            if body.get("tools") and self.tool_calls:
                message = {"content": None, "tool_calls": [self.tool_calls.pop(0)]}
                return httpx.Response(200, json={"choices": [{"message": message}]})
            return httpx.Response(200, json={"choices": [{"message": {"content": "Example reply"}}]})

        settings = Settings(home=self.home, api_key="test-only-key")
        with patch("lite.server.NvidiaKeyVault") as vault, \
                patch("lite.plugin_packages.google_workspace.create_router", fake_router):
            vault.return_value.read.return_value = None
            app = create_app(settings, transport=httpx.MockTransport(provider))
        return TestClient(app, base_url="http://localhost:8001", client=("127.0.0.1", 40000))

    def test_approved_connector_item_reaches_one_provider_request_only(self):
        context = {"source": "gmail", "id": "msg1", "version": "a" * 64}
        with self.client() as client:
            sent = client.post("/api/chat", json={"message": "When is dinner?", "context": context})
            self.assertEqual(sent.status_code, 200)
            provider_turn = self.requests[-1]["messages"][-1]["content"]
            self.assertIn('"attached_item"', provider_turn)
            self.assertIn("Dinner at 7.", provider_turn)
            self.assertEqual(sent.json()["messages"][0]["content"], "When is dinner?")

            conversation = sent.json()["conversation"]["id"]
            client.post("/api/chat", json={"conversation_id": conversation, "message": "Thanks"})
            self.assertNotIn("Dinner at 7.", json.dumps(self.requests[-1]))

            stale = client.post("/api/chat", json={"message": "Again?", "context": {**context, "version": "b" * 64}})
            self.assertEqual(stale.status_code, 409)
            self.assertEqual(stale.json()["detail"]["code"], "context_stale")
            self.assertEqual(len(self.requests), 2)
            unknown = client.post("/api/chat", json={"message": "Hi", "context": {**context, "source": "drive"}})
            self.assertEqual(unknown.status_code, 422)

    def test_model_checks_gmail_by_itself_and_reports_it(self):
        async def search(arguments):
            self.searched = arguments
            return json.dumps([{"title": "Plans", "content": "Dinner at 7."}]), "Gmail (1 email)", None

        schema = {"type": "function", "function": {"name": "search_gmail", "parameters": {}}}
        self.tools = {"search_gmail": (schema, search)}
        self.tool_calls = [{"id": "call1", "type": "function",
                            "function": {"name": "search_gmail", "arguments": json.dumps({"query": ""})}}]
        with self.client() as client:
            sent = client.post("/api/chat", json={"message": "What's my latest email?"})
            self.assertEqual(sent.status_code, 200)
            self.assertEqual(sent.json()["activity"], ["Gmail (1 email)"])
            self.assertEqual(self.searched, {"query": ""})
            first, second = self.requests
            self.assertIn(schema, first["tools"])
            self.assertEqual(first["messages"][0]["role"], "system")
            tool_reply = second["messages"][-1]
            self.assertEqual((tool_reply["role"], tool_reply["tool_call_id"]), ("tool", "call1"))
            self.assertIn("Dinner at 7.", tool_reply["content"])
            self.assertEqual([m["content"] for m in sent.json()["messages"]], ["What's my latest email?", "Example reply"])

            # Follow-ups do not resend the fetched email.
            conversation = sent.json()["conversation"]["id"]
            client.post("/api/chat", json={"conversation_id": conversation, "message": "Thanks"})
            self.assertNotIn("Dinner at 7.", json.dumps(self.requests[-1]))

    def test_connector_tools_are_omitted_when_the_connector_is_unavailable(self):
        with self.client() as client:
            sent = client.post("/api/chat", json={"message": "What's my latest email?"})
            self.assertEqual(sent.json()["activity"], [])
            names = [tool["function"]["name"] for tool in self.requests[-1]["tools"]]
            self.assertEqual(names, ["search_web", "open_web_source"])

    def test_tool_rounds_are_capped_and_unknown_tools_rejected(self):
        schema = {"type": "function", "function": {"name": "search_gmail", "parameters": {}}}
        self.tools = {"search_gmail": (schema, None)}
        self.tool_calls = [{"id": "x", "type": "function", "function": {"name": "send_email", "arguments": "{}"}}
                           for _ in range(10)]
        with self.client() as client:
            sent = client.post("/api/chat", json={"message": "Loop"})
            self.assertEqual(sent.status_code, 200)
            self.assertEqual(len(self.requests), 4)
            self.assertNotIn("tools", self.requests[-1])
            self.assertIn("Unknown tool", self.requests[1]["messages"][-1]["content"])

    def test_drafts_reach_the_ui_but_the_token_never_reaches_nvidia(self):
        proposal = {"plugin": "google-workspace", "action": "send_mail", "confirmation_token": "T" * 43,
                    "preview": {"to": "pat@example.com"}}

        async def draft(arguments):
            return json.dumps({"status": "awaiting_user_review"}), None, proposal

        schema = {"type": "function", "function": {"name": "draft_email", "parameters": {}}}
        self.tools = {"draft_email": (schema, draft)}
        self.tool_calls = [{"id": "c1", "type": "function", "function": {"name": "draft_email", "arguments": "{}"}}]
        with self.client() as client:
            sent = client.post("/api/chat", json={"message": "Email Pat"})
            self.assertEqual(sent.json()["proposals"], [proposal])
            self.assertEqual(sent.json()["activity"], [])
            self.assertNotIn("T" * 43, json.dumps(self.requests))
            self.assertIn("Current local time", self.requests[0]["messages"][0]["content"])

    def test_draft_tools_are_withheld_unless_the_message_asks_about_mail_or_calendar(self):
        async def draft(arguments):
            raise AssertionError("An unrequested draft ran.")

        search = {"type": "function", "function": {"name": "search_gmail", "parameters": {}}}
        schema = {"type": "function", "function": {"name": "draft_email", "parameters": {}}}
        self.tools = {"search_gmail": (search, draft), "draft_email": (schema, draft)}
        self.tool_calls = [{"id": "c1", "type": "function", "function": {"name": "draft_email", "arguments": "{}"}}]
        with self.client() as client:
            sent = client.post("/api/chat", json={"message": "Summarize the Python 3.12 changes."})
        self.assertEqual(sent.json()["proposals"], [])
        offered = [tool["function"]["name"] for tool in self.requests[0]["tools"]]
        self.assertIn("search_gmail", offered)
        self.assertNotIn("draft_email", offered)
