import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from lite.history import ConversationMissing, FolderMissing, History
from lite.server import create_app
from lite.settings import Settings

ORIGIN = {"Origin": "http://localhost:8001"}


class HistoryOrganizeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "history.sqlite3"
        self.history = History(self.path)
        self.history.initialize()

    def count(self, sql, *args):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(sql, args).fetchone()[0]

    def test_existing_database_gains_folder_and_archive_columns(self):
        legacy = self.path.with_name("legacy.sqlite3")
        with closing(sqlite3.connect(legacy)) as db, db:
            db.execute("CREATE TABLE conversations (id TEXT PRIMARY KEY, title TEXT NOT NULL, updated_at TEXT NOT NULL)")
            db.execute("INSERT INTO conversations VALUES ('old', 'Old chat', '2026-01-01T00:00:00.000+00:00')")
        history = History(legacy)
        history.initialize()
        history.initialize()
        self.assertEqual(history.list_conversations(), [{
            "id": "old", "title": "Old chat", "updated_at": "2026-01-01T00:00:00.000+00:00",
            "folder_id": None, "archived_at": None,
        }])
        conversation, _ = history.record_turn(None, None, "New", "Reply")
        self.assertIsNone(conversation["folder_id"])

    def test_delete_removes_messages_and_sources(self):
        kept, _ = self.history.record_turn(None, None, "Keep", "Kept reply", [{"url": "https://a.example"}])
        gone, _ = self.history.record_turn(None, None, "Gone", "Gone reply", [{"url": "https://b.example"}])
        self.history.delete_conversation(gone["id"])
        self.assertEqual([c["id"] for c in self.history.list_conversations()], [kept["id"]])
        self.assertEqual(self.count("SELECT COUNT(*) FROM messages WHERE conversation_id = ?", gone["id"]), 0)
        self.assertEqual(self.count("SELECT COUNT(*) FROM messages"), 2)
        self.assertEqual(self.count("SELECT COUNT(*) FROM message_sources"), 1)
        with self.assertRaises(ConversationMissing):
            self.history.read(gone["id"])
        with self.assertRaises(ConversationMissing):
            self.history.delete_conversation(gone["id"])

    def test_archived_chats_leave_the_default_list_and_return_when_continued(self):
        chat, messages = self.history.record_turn(None, None, "Start", "Reply")
        archived = self.history.update_conversation(chat["id"], archived=True)
        self.assertIsNotNone(archived["archived_at"])
        self.assertEqual(self.history.list_conversations(), [])
        self.assertEqual([c["id"] for c in self.history.list_conversations(archived=True)], [chat["id"]])
        self.history.update_conversation(chat["id"], archived=False)
        self.assertEqual([c["id"] for c in self.history.list_conversations()], [chat["id"]])
        self.history.update_conversation(chat["id"], archived=True)
        self.history.record_turn(chat["id"], messages[-1]["id"], "More", "More reply")
        self.assertEqual(self.history.list_conversations(archived=True), [])

    def test_folders_hold_chats_and_deleting_one_keeps_its_chats(self):
        chat, _ = self.history.record_turn(None, None, "Start", "Reply")
        work = self.history.create_folder("Work")
        self.assertEqual(self.history.update_conversation(chat["id"], folder_id=work["id"])["folder_id"], work["id"])
        self.assertEqual(self.history.rename_folder(work["id"], "Job")["name"], "Job")
        self.assertEqual([f["name"] for f in self.history.list_folders()], ["Job"])
        with self.assertRaises(FolderMissing):
            self.history.update_conversation(chat["id"], folder_id=str(uuid4()))
        self.assertEqual(self.history.read(chat["id"])[0]["folder_id"], work["id"])
        self.history.delete_folder(work["id"])
        self.assertEqual(self.history.list_folders(), [])
        self.assertIsNone(self.history.read(chat["id"])[0]["folder_id"])
        with self.assertRaises(FolderMissing):
            self.history.delete_folder(work["id"])


class OrganizeRouteTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)

    def client(self):
        def provider(request):
            return httpx.Response(200, json={"choices": [{"message": {"content": "Reply"}}]})
        app = create_app(Settings(home=self.home, api_key="test-only-key"), transport=httpx.MockTransport(provider))
        return TestClient(app, base_url="http://localhost:8001", client=("127.0.0.1", 40000))

    def test_routes_archive_move_and_delete_chats(self):
        with self.client() as client:
            chat = client.post("/api/chat", headers=ORIGIN, json={"message": "Hello"}).json()["conversation"]
            path = "/api/conversations/" + chat["id"]

            created = client.post("/api/folders", headers=ORIGIN, json={"name": "  Trips  "})
            self.assertEqual(created.status_code, 201)
            folder = created.json()["folder"]
            self.assertEqual(folder["name"], "Trips")
            self.assertEqual(client.post("/api/folders", headers=ORIGIN, json={"name": " "}).status_code, 422)
            renamed = client.patch("/api/folders/" + folder["id"], headers=ORIGIN, json={"name": "Travel"})
            self.assertEqual(renamed.json()["folder"]["name"], "Travel")

            moved = client.patch(path, headers=ORIGIN, json={"folder_id": folder["id"]}).json()["conversation"]
            self.assertEqual(moved["folder_id"], folder["id"])
            listing = client.get("/api/conversations").json()
            self.assertEqual(listing["folders"][0]["name"], "Travel")
            self.assertEqual(listing["conversations"][0]["folder_id"], folder["id"])
            missing_folder = client.patch(path, headers=ORIGIN, json={"folder_id": str(uuid4())})
            self.assertEqual(missing_folder.status_code, 404)
            self.assertEqual(client.patch(path, headers=ORIGIN, json={"archived": None}).status_code, 422)
            unfiled = client.patch(path, headers=ORIGIN, json={"folder_id": None}).json()["conversation"]
            self.assertIsNone(unfiled["folder_id"])

            client.patch(path, headers=ORIGIN, json={"archived": True})
            self.assertEqual(client.get("/api/conversations").json()["conversations"], [])
            archived = client.get("/api/conversations?archived=true").json()["conversations"]
            self.assertEqual([c["id"] for c in archived], [chat["id"]])
            client.patch(path, headers=ORIGIN, json={"archived": False})
            self.assertEqual(len(client.get("/api/conversations").json()["conversations"]), 1)

            self.assertEqual(client.delete("/api/folders/" + folder["id"], headers=ORIGIN).status_code, 200)
            self.assertEqual(client.delete("/api/folders/" + folder["id"], headers=ORIGIN).status_code, 404)
            self.assertEqual(client.delete(path, headers=ORIGIN).status_code, 200)
            self.assertEqual(client.get(path).status_code, 404)
            self.assertEqual(client.delete(path, headers=ORIGIN).status_code, 404)
            self.assertEqual(client.patch(path, headers=ORIGIN, json={"archived": True}).status_code, 404)

    def test_cross_origin_pages_cannot_change_chats(self):
        with self.client() as client:
            chat = client.post("/api/chat", headers=ORIGIN, json={"message": "Hello"}).json()["conversation"]
            path = "/api/conversations/" + chat["id"]
            other = {"Origin": "https://other.example"}
            self.assertEqual(client.delete(path, headers=other).status_code, 403)
            self.assertEqual(client.patch(path, headers=other, json={"archived": True}).status_code, 403)
            self.assertEqual(client.post("/api/folders", headers=other, json={"name": "X"}).status_code, 403)
            self.assertEqual(client.get(path).status_code, 200)
