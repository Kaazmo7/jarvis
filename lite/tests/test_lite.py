import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from lite.history import ConversationChanged, History
from lite import research
from lite.server import MAX_CUSTOM_MODELS, create_app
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

    def test_model_can_offer_computer_use_without_starting_a_task(self):
        purpose = "Bring the spreadsheet app to the foreground"
        def provider(request):
            body = json.loads(request.content)
            names = [tool["function"]["name"] for tool in body.get("tools", [])]
            if "request_computer_use" not in names:
                return self.provider(request)
            self.assertEqual(names, ["request_computer_use", "search_web", "open_web_source"])
            return httpx.Response(200, json={"choices": [{"message": {"tool_calls": [{
                "id": "computer", "type": "function", "function": {
                    "name": "request_computer_use", "arguments": json.dumps({"purpose": purpose}),
                },
            }]}}]})

        prompt = {"message": "Bring up the spreadsheet app I use."}
        with patch("lite.server.sys") as platform, self.client(transport=provider, api_key=self.expected_key) as client:
            platform.platform = "win32"
            self.assertNotIn("computer_proposal", client.post("/api/chat", json=prompt).json())
            client.put("/api/plugins/computer-use", json={"enabled": True}).raise_for_status()
            before = client.get("/api/conversations").json()
            response = client.post("/api/chat", json=prompt)
            self.assertEqual(response.json(), {"computer_proposal": {"purpose": purpose}})
            self.assertEqual(client.get("/api/conversations").json(), before)
            self.assertIsNone(client.get("/api/plugins/computer-use/task").json()["task"])

    def test_file_deliverable_offers_computer_use_before_research(self):
        brief = "Create a Markdown comparison brief using https://docs.python.org/3.12/whatsnew/3.12.html"
        chart = "Make me a chart in Excel of world population by religion"
        with (
            patch.object(research, "search") as search, patch.object(research, "open_source") as opened,
            patch("lite.server.sys") as platform, self.client(api_key=self.expected_key) as client,
        ):
            platform.platform = "win32"
            client.put("/api/plugins/computer-use", json={"enabled": True}).raise_for_status()
            first = client.post("/api/chat", json={"message": brief}).json()
            second = client.post("/api/chat", json={"message": chart}).json()
        self.assertEqual(first, {"computer_proposal": {"purpose": brief, "deliverable": "text_brief"}})
        self.assertEqual(second, {"computer_proposal": {"purpose": chart, "deliverable": "excel_chart"}})
        self.assertEqual(self.requests, [])
        search.assert_not_called()
        opened.assert_not_called()

    def test_a_reply_cut_off_by_the_length_limit_says_so(self):
        def provider(request):
            return httpx.Response(200, json={"choices": [{"finish_reason": "length", "message": {"content": ""}}]})

        with self.client(transport=provider, api_key=self.expected_key) as client:
            response = client.post("/api/chat", json={"message": "Explain Excel charts."})
        self.assertEqual(response.status_code, 502)
        self.assertIn("length limit", response.json()["detail"])

    def test_chat_falls_back_for_a_model_that_rejects_tools(self):
        def provider(request):
            if json.loads(request.content).get("tools"):
                return httpx.Response(400, json={"message": "This model does not support tools."})
            return self.provider(request)

        with patch("lite.server.sys") as platform, self.client(transport=provider, api_key=self.expected_key) as client:
            platform.platform = "win32"
            client.put("/api/plugins/computer-use", json={"enabled": True}).raise_for_status()
            response = client.post("/api/chat", json={"message": "Explain Excel charts."})
            self.assertEqual(response.json()["messages"][-1]["content"], "Reply to Explain Excel charts.")

    def test_opened_pages_reach_the_model_verbatim_not_json_escaped(self):
        code = r"""f"{", ".join(songs)}" and print(f"{'\n'.join(songs)}")"""
        page = {"source_id": 1, "title": "What’s New", "url": "https://docs.example/new", "text": code, "links": []}
        rendered = research.tool_text(page)
        self.assertIn(code, rendered)
        self.assertNotIn('\\"', rendered.partition("<<<PAGE TEXT")[2])
        self.assertEqual(research.tool_text({"error": "No results."}), '{"error": "No results."}')

    def test_arithmetic_and_file_only_requests_make_no_web_calls(self):
        with patch.object(research, "search") as search, patch.object(research, "open_source") as opened:
            with self.client(api_key=self.expected_key) as client:
                client.post("/api/chat", json={"message": "What's 2+2?"}).raise_for_status()
                client.post("/api/chat", json={
                    "message": "Use only the attached file to compare these figures.",
                    "file_context": {"title": "sales.csv", "content": "Q1,12\nQ2,18"},
                }).raise_for_status()
            self.assertEqual(len(self.requests), 2)
            self.assertTrue(all("tools" not in request for request in self.requests))
            search.assert_not_called()
            opened.assert_not_called()

    def test_auto_research_opens_a_source_checks_the_answer_and_persists_citations(self):
        url = "https://publisher.example/report"
        def tool(name, arguments):
            return {"tool_calls": [{"id": name, "type": "function",
                                    "function": {"name": name, "arguments": json.dumps(arguments)}}]}
        steps = iter([
            tool("search_web", {"query": "publisher annual report"}),
            tool("open_web_source", {"url": url}),
            {"content": "The annual count was 8 [1]."},
            {"content": '{"passed":false,"issues":["The 2020 count was 9."]}'},
            {"content": "The 2020 count was 9 [1]."},
            {"content": json.dumps({"passed": True, "issues": [], "claims": [
                {"claim": "The 2020 count was 9.", "quote": "In 2020, the count was 9.", "supported": True}]})},
        ])
        def provider(request):
            self.requests.append(json.loads(request.content))
            return httpx.Response(200, json={"choices": [{"message": next(steps)}]})

        with (
            patch.object(research, "search", return_value=[{"title": "Report", "url": url}]) as search,
            patch.object(research, "open_source", return_value={
                "title": "Report", "url": url, "text": "In 2020, the count was 9.", "links": [],
            }) as opened,
            self.client(transport=provider, api_key=self.expected_key,
                        model="nvidia/nemotron-3.5-lightning-30b-a3b") as client,
        ):
            result = client.post("/api/chat", json={"message": "What was the count in the latest published report?"})
            result.raise_for_status()
            data = result.json()
            self.assertEqual(data["messages"][-1]["content"], "The 2020 count was 9 [1].")
            self.assertEqual(data["messages"][-1]["sources"], [{"source_id": 1, "title": "Report", "url": url}])
            persisted = client.get("/api/conversations/" + data["conversation"]["id"]).json()
            self.assertEqual(persisted["messages"], data["messages"])
            search.assert_called_once_with("publisher annual report", "")
            opened.assert_called_once_with(url)
            self.assertEqual(self.requests[0]["max_tokens"], 8192)
            self.assertNotIn("reasoning_budget", self.requests[0])
            for review in (self.requests[3], self.requests[5]):
                self.assertEqual(review["max_tokens"], 8192)
                self.assertEqual(review["reasoning_budget"], 3072)
                self.assertNotIn("tools", review)

    def test_public_reader_rejects_private_dns_addresses(self):
        with patch.object(research.socket, "getaddrinfo", return_value=[
            (2, 1, 6, "", ("127.0.0.1", 443)),
        ]), patch.object(research, "HTTPSConnection") as connection:
            with self.assertRaisesRegex(ValueError, "public address"):
                research.open_source("https://private.example/")
            connection.assert_not_called()

    def test_model_catalog_selection_persists_and_routes_chat(self):
        chosen = "example/alternate-chat"

        def provider(request):
            if request.method == "GET":
                self.assertEqual(str(request.url), "https://integrate.api.nvidia.com/v1/models")
                self.assertNotIn("Authorization", request.headers)
                return httpx.Response(200, json={"data": [
                    {"id": chosen, "model_type": "llm"},
                    {"id": DEFAULT_MODEL},
                    {"id": "example/embed", "model_type": "embedding"},
                ]})
            return self.provider(request)

        with self.client(transport=provider, api_key=self.expected_key) as client:
            self.assertEqual(client.get("/api/models").json(), {"models": [chosen, DEFAULT_MODEL]})
            self.assertEqual(client.put("/api/settings/model", json={"model": "bad model"}).status_code, 422)
            self.assertEqual(client.put("/api/settings/model", json={"model": chosen},
                                        headers={"Origin": "https://other.example"}).status_code, 403)
            self.assertEqual(client.put("/api/settings/model", json={"model": chosen}).json()["model"], chosen)
        with self.client(api_key=self.expected_key) as client:
            self.assertEqual(client.get("/api/status").json()["model"], chosen)
            self.assertEqual(client.post("/api/chat", json={"message": "Hello"}).status_code, 200)
            self.assertEqual(self.requests[-1]["model"], chosen)
            self.assertNotIn("chat_template_kwargs", self.requests[-1])
            self.assertEqual(client.put("/api/settings/model", json={"model": None}).json()["model"], DEFAULT_MODEL)

    def streaming_provider(self, pieces, status=200):
        def provider(request):
            body = json.loads(request.content)
            self.requests.append(body)
            if status != 200:
                return httpx.Response(status, json={"detail": "provider detail is private"})
            self.assertTrue(body["stream"])
            chunks = [{"choices": [{"delta": {"content": piece}}]} for piece in pieces]
            chunks.append({"choices": [{"delta": {}, "finish_reason": "stop"}]})
            text = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"
            return httpx.Response(200, text=text, headers={"Content-Type": "text/event-stream"})
        return provider

    def stream_events(self, client, message):
        with client.stream("POST", "/api/chat/stream", json={"message": message}) as response:
            self.assertEqual(response.headers["content-type"], "application/x-ndjson")
            return [json.loads(line) for line in response.iter_lines() if line]

    def test_chat_stream_sends_text_as_it_arrives_then_saves_the_turn(self):
        pieces = ["<|channel>thought", "hidden plan<channel|>", "Hello", " there", "!"]
        with self.client(transport=self.streaming_provider(pieces), api_key=self.expected_key) as client:
            events = self.stream_events(client, "Hi")
            deltas = [event["text"] for event in events if event["type"] == "delta"]
            self.assertEqual(deltas, ["Hello", " there", "!"])
            done = events[-1]
            self.assertEqual(done["type"], "done")
            self.assertEqual([m["content"] for m in done["messages"]], ["Hi", "Hello there!"])
            saved = client.get(f"/api/conversations/{done['conversation']['id']}").json()["messages"]
            self.assertEqual(saved[-1]["content"], "Hello there!")

    def test_chat_stream_reports_provider_errors_as_an_event(self):
        with self.client(transport=self.streaming_provider([], status=429), api_key=self.expected_key) as client:
            events = self.stream_events(client, "Hi")
        self.assertEqual(events, [{"type": "error", "status": 429,
                                   "detail": "NVIDIA is rate limiting requests. Wait a moment and try again."}])

    def test_a_failing_model_falls_back_to_the_backup_model(self):
        from lite.server import FALLBACK_MODEL

        def provider(request):
            body = json.loads(request.content)
            self.requests.append(body)
            if self.provider_status != 200:
                return httpx.Response(self.provider_status, json={"detail": "denied"})
            if body["model"] != FALLBACK_MODEL:
                return httpx.Response(404, json={"detail": "Function not found"})
            return httpx.Response(200, json={"choices": [{"message": {"content": "Backup reply"}}]})

        with self.client(transport=provider, api_key=self.expected_key) as client:
            result = client.post("/api/chat", json={"message": "Hi"}).json()
            self.assertEqual(result["messages"][-1]["content"], "Backup reply")
            self.assertEqual(result["fallback"], {"from": DEFAULT_MODEL, "to": FALLBACK_MODEL})
            self.assertEqual([request["model"] for request in self.requests], [DEFAULT_MODEL, FALLBACK_MODEL])
            # Auth and credit problems are not the model's fault, so they don't switch models.
            self.requests.clear()
            self.provider_status = 401
            self.assertEqual(client.post("/api/chat", json={"message": "Hi"}).status_code, 502)
            self.assertEqual(len(self.requests), 1)

    def test_a_model_that_never_starts_streaming_falls_back(self):
        from lite import server
        from lite.server import FALLBACK_MODEL

        class Silent(httpx.AsyncByteStream):
            async def __aiter__(self):
                await asyncio.sleep(5)
                yield b""

        def provider(request):
            body = json.loads(request.content)
            self.requests.append(body["model"])
            if body["model"] != FALLBACK_MODEL:
                return httpx.Response(200, stream=Silent(), headers={"Content-Type": "text/event-stream"})
            return self.streaming_provider(["Backup", " reply"])(request)

        with patch.object(server, "FIRST_BYTE_SECONDS", 0.2), \
                self.client(transport=provider, api_key=self.expected_key) as client:
            events = self.stream_events(client, "Hi")
        self.assertEqual(self.requests[0], DEFAULT_MODEL)
        self.assertIn({"type": "status", "text": "That model didn't answer, asking a backup model"}, events)
        self.assertEqual(events[-1]["fallback"], {"from": DEFAULT_MODEL, "to": FALLBACK_MODEL})
        self.assertEqual(events[-1]["messages"][-1]["content"], "Backup reply")

    def test_diagnostics_report_lists_facts_and_recent_problems_but_no_key(self):
        from lite import diagnostics
        diagnostics.RECENT.clear()
        self.provider_status = 504
        with self.client(api_key=self.expected_key) as client:
            self.assertEqual(client.post("/api/chat", json={"message": "Hi"}).status_code, 502)
            diagnostics.record("lite.test", f"failed reading {Path.home() / 'secret.txt'}")
            report = client.get("/api/diagnostics").json()["report"]
        self.assertIn("App version: running from source", report)
        self.assertIn("NVIDIA key: saved", report)
        self.assertIn(f"Model: {DEFAULT_MODEL} (default)", report)
        self.assertIn("POST /api/chat 502: NVIDIA could not complete the request. Try again.", report)
        self.assertIn("failed reading ~", report)
        self.assertNotIn(str(Path.home()), report)
        self.assertNotIn(self.expected_key, report)
        self.assertNotIn("Hi", report.split("Recent problems")[1])

    def test_saved_models_join_the_catalog_and_persist(self):
        def provider(request):
            return httpx.Response(200, json={"data": [{"id": DEFAULT_MODEL}, {"id": "google/gemma-3-4b-it"}]})

        mine = "example/brand-new-model"
        with self.client(transport=provider, api_key=self.expected_key) as client:
            # Dead models NVIDIA still lists stay out of the picker.
            self.assertEqual(client.get("/api/models").json(), {"models": [DEFAULT_MODEL]})
            self.assertEqual(client.post("/api/settings/custom-models", json={"model": "not a model"}).status_code, 422)
            self.assertEqual(client.post("/api/settings/custom-models", json={"model": mine},
                                         headers={"Origin": "https://other.example"}).status_code, 403)
            self.assertEqual(client.post("/api/settings/custom-models", json={"model": mine}).json(), {"models": [mine]})
            self.assertEqual(client.post("/api/settings/custom-models", json={"model": mine}).json(), {"models": [mine]})
            self.assertEqual(client.get("/api/models").json(), {"models": [mine, DEFAULT_MODEL]})
        with self.client(transport=provider, api_key=self.expected_key) as client:
            self.assertEqual(client.get("/api/settings/custom-models").json(), {"models": [mine]})
            for number in range(MAX_CUSTOM_MODELS - 1):
                self.assertEqual(client.post("/api/settings/custom-models", json={"model": f"example/m{number}"}).status_code, 200)
            full = client.post("/api/settings/custom-models", json={"model": "example/one-too-many"})
            self.assertEqual(full.status_code, 400)
            self.assertIn("up to 20", full.json()["detail"])
            remaining = client.delete("/api/settings/custom-models", params={"model": mine}).json()["models"]
            self.assertNotIn(mine, remaining)
            self.assertEqual(len(remaining), MAX_CUSTOM_MODELS - 1)

    def test_chat_uses_nvidia_and_reopens_persistent_history(self):
        with self.client(api_key="test-only-key") as client:
            self.assertIn("Jarvis Lite", client.get("/").text)
            for asset in ("chat.js", "markdown.js", "vendor/markdown-it/markdown-it.esm.min.js"):
                module = client.get("/assets/" + asset)
                self.assertEqual(module.status_code, 200)
                self.assertRegex(module.headers["content-type"], r"^(?:application|text)/javascript\b")
            status = client.get("/api/status").json()
            self.assertFalse(status.pop("wake_word")["listening"])
            self.assertEqual(status, {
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
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.requests[1]["messages"][1:], [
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
            self.assertEqual(client.get("/api/conversations").json(), {"conversations": [], "folders": []})
            self.assertEqual(client.get("/auth/login").status_code, 404)
        self.assertEqual(self.requests, [])

    def test_voice_is_optional_and_transcribes_to_a_draft(self):
        headers = {"Content-Type": "audio/webm;codecs=opus"}
        with self.client() as client:
            self.assertEqual(client.post("/api/transcribe", content=b"audio", headers=headers).status_code, 404)
        with (
            patch("lite.server.find_spec", return_value=object()),
            patch("lite.server.voice.transcribe", return_value="Editable text") as recognize,
            self.client() as client,
        ):
            client.put("/api/plugins/voice", json={"enabled": True}).raise_for_status()
            self.assertTrue(client.get("/api/status").json()["voice"])
            result = client.post("/api/transcribe", content=b"audio", headers=headers)
            self.assertEqual(result.json(), {"text": "Editable text"})
            recognize.assert_called_once_with(b"audio")
            self.assertEqual(client.get("/api/conversations").json(), {"conversations": [], "folders": []})
            with patch("lite.server.MAX_AUDIO_BYTES", 2):
                oversized = client.post("/api/transcribe", content=b"audio", headers=headers)
            self.assertEqual(oversized.status_code, 413)
            client.put("/api/plugins/voice", json={"enabled": False}).raise_for_status()
            self.assertEqual(client.post("/api/transcribe", content=b"audio", headers=headers).status_code, 404)
        with patch("lite.server.find_spec", return_value=object()), self.client(voice_enabled=True) as client:
            self.assertFalse(client.get("/api/status").json()["voice"])
        self.assertEqual(self.requests, [])

    def test_voice_playback_requires_plugin_and_returns_local_audio(self):
        with (
            patch("lite.server.find_spec", return_value=object()),
            patch("lite.server.voice.speak", return_value=b"RIFF-test") as synthesize,
            self.client() as client,
        ):
            data = {"text": "Read this"}
            self.assertEqual(client.post("/api/voice/speak", json=data).status_code, 404)
            client.put("/api/plugins/voice", json={"enabled": True}).raise_for_status()
            if not client.get("/api/status").json().get("voice_playback"):
                return
            output = client.post("/api/voice/speak", json=data)
            self.assertEqual(output.headers["content-type"], "audio/wav")
            self.assertEqual(output.content, b"RIFF-test")
            synthesize.assert_called_once_with("Read this")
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
            self.assertEqual({plugin["id"] for plugin in catalog}, {"notes", "templates", "google-workspace", "voice", "computer-use", "wake-word"})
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
