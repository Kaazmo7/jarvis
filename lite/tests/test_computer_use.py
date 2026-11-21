import json
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from lite.attachments import preview
from lite import research
from lite.plugin_packages.computer_use import create_router, outputs, windows

BASE = "/api/plugins/computer-use/task"
LOCAL = {"Origin": "http://testserver"}


def test_document_previews_extract_selected_text():
    from docx import Document
    from openpyxl import Workbook
    from pptx import Presentation
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    text = "Jarvis document fixture"
    word = Document()
    word.add_paragraph(text)
    workbook = Workbook()
    workbook.active["A1"] = text
    slides = Presentation()
    slides.slides.add_slide(slides.slide_layouts[0]).shapes.title.text = text
    pdf = PdfWriter()
    page = pdf.add_blank_page(612, 792)
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): DictionaryObject({
            NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })}),
    })
    content = DecodedStreamObject()
    content.set_data(f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("ascii"))
    page[NameObject("/Contents")] = content
    for kind, write in (("docx", word.save), ("xlsx", workbook.save), ("pptx", slides.save), ("pdf", pdf.write)):
        data = BytesIO()
        write(data)
        result = preview(kind, data.getvalue())
        assert text in result["content"]
        assert not result["truncated"]


def test_output_names_are_safe_and_temporary_unless_save_is_requested(tmp_path):
    with (
        patch.object(outputs, "gettempdir", return_value=str(tmp_path / "Temp")),
        patch.object(outputs, "saved_root", return_value=tmp_path / "Saved Files"),
    ):
        write = lambda path: outputs.write_text(path, "Fixture")
        temporary = outputs.create("Make a report. Don't save it.", "../Q1: sales", ".md", write)
        assert temporary.path.name == "Q1 sales.md"
        assert temporary.path.is_relative_to(tmp_path / "Temp")
        assert outputs.lookup(temporary.scope, temporary.path.name) == temporary.path.resolve()
        assert not outputs.save_requested("Make a chart about ways to save the planet.")
        first = outputs.create("Save this report.", "Sales summary.md", ".md", write)
        second = outputs.create("Save this report.", "Sales summary.md", ".md", write)
        assert first.path.name == "Sales summary.md"
        assert second.path.name == "Sales summary (2).md"
        assert first.path.is_relative_to(tmp_path / "Saved Files")
        assert not first.public()["temporary"]


@unittest.skipUnless(sys.platform == "win32", "Desktop sessions are available on Windows.")
class ComputerUseTests(unittest.TestCase):
    def start_client(self, steps, mail=None, confirm_mail=None, key="synthetic-key"):
        async def credentials():
            return key, "synthetic-model"

        async def provider(_client, _key, _model, messages, _tools):
            self.provider_history = list(messages)
            step = next(steps, None)
            if step is None:
                return {"content": "Finished."}
            if isinstance(step, str):
                return {"content": step}
            if isinstance(step, Exception):
                raise step
            if isinstance(step, dict):
                return step
            name, arguments = step
            return {"tool_calls": [{"id": name, "type": "function", "function": {
                "name": name, "arguments": json.dumps(arguments),
            }}]}

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        temporary_outputs = patch.object(outputs, "gettempdir", return_value=str(Path(folder.name) / "Temp"))
        saved_outputs = patch.object(outputs, "saved_root", return_value=Path(folder.name) / "Saved Files")
        for patcher in (temporary_outputs, saved_outputs):
            patcher.start()
            self.addCleanup(patcher.stop)
        app = FastAPI()
        app.state.nvidia = None
        app.include_router(create_router(
            Path(folder.name), lambda: True, credentials, provider, lambda reply: reply["content"], mail, confirm_mail,
        ))
        return TestClient(app)

    def await_state(self, client, state, previous=None):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            task = client.get(BASE).json()["task"]
            if task and task["state"] == state and (not previous or task["approval"]["id"] != previous):
                return task
            time.sleep(.025)
        self.fail(f"Task did not reach {state}.")

    def decision(self, client, task, allow, headers=LOCAL):
        return client.post(f"{BASE}/{task['id']}/approval/{task['approval']['id']}",
                           json={"allow": allow}, headers=headers)

    def test_one_task_moves_across_apps_and_requires_separate_approvals(self):
        draft = {"to": "review@example.org", "subject": "Review", "body": "Draft text"}
        secret = "fixture-mail-confirmation-secret"
        mail = AsyncMock(return_value={"preview": {"from": "me@example.org", **draft}, "confirmation_token": secret})
        confirm_mail = AsyncMock()
        steps = iter([
            ("list_windows", {}), ("inspect_window", {"window": 4}), ("focus_window", {"window": 7}),
            ("draft_notepad", {"text": "Draft text"}),
            ("request_send_email", draft), ("request_remove_file", {"path": "demo.txt"}),
            ("request_windows_app_theme", {"mode": "dark"}),
        ])
        with (
            patch.object(windows, "windows", return_value={4: (5, "Spreadsheet"), 7: (9, "Explorer")}),
            patch.object(windows, "inspect", return_value=[]) as inspect,
            patch.object(windows, "focus", return_value=True) as focus,
            patch.object(windows, "open_app"),
            patch.object(windows, "user_file", return_value=(Path("example.txt"), (1, 2, 3, 4))),
            patch.object(windows, "recoverable_remove") as remove,
            patch.object(windows, "app_theme") as theme,
            self.start_client(steps, mail, confirm_mail) as client,
        ):
            self.assertEqual(client.post(BASE, json={"task": "Example"}).status_code, 403)
            client.post(BASE, json={"task": "Review the spreadsheet and prepare my draft."}, headers=LOCAL).raise_for_status()
            email = self.await_state(client, "approval")
            inspect.assert_called_once_with(4, 5, None)
            focus.assert_called_once_with(7)
            self.assertEqual(email["approval"]["fields"]["Message"], "Draft text")
            self.assertNotIn(secret, json.dumps(email))
            confirm_mail.assert_not_awaited()
            self.assertEqual(self.decision(client, email, True, headers={}).status_code, 403)
            self.decision(client, email, True).raise_for_status()
            self.assertEqual(self.decision(client, email, True).status_code, 409)
            removal = self.await_state(client, "approval", email["approval"]["id"])
            confirm_mail.assert_awaited_once_with(secret)
            self.assertIn("Recovery folder", removal["approval"]["fields"])
            remove.assert_not_called()
            self.decision(client, removal, False).raise_for_status()
            setting = self.await_state(client, "approval", removal["approval"]["id"])
            theme.assert_not_called()
            self.assertEqual(setting["approval"]["fields"], {"New mode": "dark"})
            self.decision(client, setting, True).raise_for_status()
            self.await_state(client, "done")
            remove.assert_not_called()
            theme.assert_called_once_with("dark")
            self.assertNotIn(secret, json.dumps(self.provider_history))

    def test_stopping_revokes_a_pending_approval(self):
        steps = iter([("request_windows_app_theme", {"mode": "dark"})])
        with patch.object(windows, "app_theme", Mock()) as theme, self.start_client(steps) as client:
            client.post(BASE, json={"task": "Change app theme."}, headers=LOCAL).raise_for_status()
            pending = self.await_state(client, "approval")
            client.post(f"{BASE}/{pending['id']}/stop", headers=LOCAL).raise_for_status()
            self.await_state(client, "stopped")
            self.assertEqual(self.decision(client, pending, True).status_code, 409)
            theme.assert_not_called()

    def test_approved_direct_launch_runs_without_a_model_key(self):
        data = {"task": "Can you open Excel for me?", "launch_app": "excel"}
        with patch.object(windows, "open_app") as launch, self.start_client(iter([]), key="") as client:
            self.assertEqual(client.post(BASE, json=data).status_code, 403)
            launch.assert_not_called()
            client.post(BASE, json=data, headers=LOCAL).raise_for_status()
            completed = self.await_state(client, "done")
            self.assertIn("Microsoft Excel", completed["result"])
            launch.assert_called_once_with("excel")
            self.assertFalse(hasattr(self, "provider_history"))

    def test_task_continues_after_opening_excel_and_creates_a_downloadable_chart(self):
        from openpyxl import load_workbook

        steps = iter([
            {"tool_calls": [
                {"id": "first", "type": "function", "function": {"name": "open_app", "arguments": '{"app":"excel"}'}},
                {"id": "second", "type": "function", "function": {"name": "open_app", "arguments": '{"app":"notepad"}'}},
            ]},
            ("open_app", {"app": "excel"}),
            "Excel is open. You can create the chart yourself.",
            ("create_excel_chart", {
                "title": "Share by group", "category_label": "Group", "value_label": "Share",
                "rows": [{"label": "=1+1", "value": .25}, {"label": "Other", "value": .75}], "percent": True,
                "source": "Example data",
            }),
            ("finish_task", {"outcome": "completed", "summary": "I created the chart."}),
            '{"passed":true,"issues":[]}',
        ])
        with patch.object(windows, "open_app") as launch, self.start_client(steps) as client:
            client.post(BASE, json={"task": "Make a chart in Excel.", "deliverable": "excel_chart"},
                        headers=LOCAL).raise_for_status()
            task = self.await_state(client, "done")
            self.assertEqual(task["outcome"], "completed")
            self.assertEqual(launch.call_count, 2)
            file = task["files"][0]
            self.assertEqual(launch.call_args.args[1].name, "Share by group.xlsx")
            self.assertTrue(file["temporary"])
            self.assertIn("Temp", Path(file["path"]).parts)
            self.assertIn(file["path"], task["result"])
            response = client.get(file["url"])
            response.raise_for_status()
            workbook = load_workbook(BytesIO(response.content))
            sheet = workbook.active
            self.assertEqual(sheet["A2"].data_type, "s")
            self.assertEqual(sheet["B2"].number_format, "0.0%")
            self.assertEqual(sheet["B3"].value, .75)
            self.assertEqual(len(sheet._charts), 1)
            workbook.close()

    def test_opening_excel_is_not_a_completed_chart_task(self):
        steps = iter([
            ("open_app", {"app": "excel"}),
            ("finish_task", {"outcome": "completed", "summary": "Excel is open."}),
            ("finish_task", {"outcome": "partial", "summary": "Excel is open, but the data is missing."}),
        ])
        with patch.object(windows, "open_app"), self.start_client(steps) as client:
            client.post(BASE, json={"task": "Make a chart in Excel.", "deliverable": "excel_chart"},
                        headers=LOCAL).raise_for_status()
            task = self.await_state(client, "done")
            self.assertEqual(task["outcome"], "partial")
            self.assertIn("did not create an Excel chart workbook", task["result"])

    def test_sourced_brief_is_revised_and_reopened_after_verification_failure(self):
        url = "https://publisher.example/report"
        steps = iter([
            ("search_web", {"query": "Example publisher report"}),
            ("open_web_source", {"url": url}),
            ("create_text_brief", {"title": "Comparison", "body": "The total was 8 [1]."}),
            ("finish_task", {"outcome": "completed", "summary": "Brief saved."}),
            '{"passed":false,"issues":["The source says 9."]}',
            ("create_text_brief", {"title": "Comparison", "body": "# Comparison\n\nThe total was 9 [1]."}),
            ("finish_task", {"outcome": "completed", "summary": "Verified brief saved."}),
            json.dumps({"passed": True, "issues": [], "claims": [
                {"claim": "The total was 9.", "quote": "the total was 9", "supported": True}]}),
        ])
        with (
            patch.object(research, "search", return_value=[{"url": url, "title": "Report"}]),
            patch.object(research, "open_source", return_value={
                "url": url, "title": "Report", "text": "The total was 9.", "links": [],
            }),
            self.start_client(steps) as client,
        ):
            client.post(BASE, json={"task": "Look this up and save a comparison brief.", "deliverable": "text_brief"},
                        headers=LOCAL).raise_for_status()
            task = self.await_state(client, "done")
            self.assertEqual(task["outcome"], "completed")
            review = json.loads(self.provider_history[-1]["content"])["actual_output"]["brief"]
            self.assertTrue(review["temporary"])
            self.assertEqual(Path(review["path"]).name, review["name"])
            self.assertIn("The total was 9 [1]", review["content"])
            response = client.get("/api/plugins/computer-use/briefs/" + task["brief"])
            response.raise_for_status()
            self.assertIn("The total was 9 [1]", response.text)
            self.assertEqual(response.text.count("# Comparison"), 1)
            self.assertIn(url, response.text)
            self.assertIn("Checked the result against the task and its evidence.", task["activity"])
            self.assertEqual(task["files"][0]["name"], "Comparison (2).md")
            self.assertFalse(task["files"][0]["temporary"])
            self.assertIn("Saved Files", Path(task["files"][0]["path"]).parts)
            self.assertEqual(len(list(Path(task["files"][0]["path"]).parent.glob("*.md"))), 1)

    def test_a_provider_failure_after_saving_keeps_the_unverified_file_in_view(self):
        from fastapi import HTTPException
        steps = iter([
            ("create_text_brief", {"title": "Comparison", "body": "The total was 9."}),
            HTTPException(502, "NVIDIA returned no reply. Try sending again."),
        ])
        with self.start_client(steps) as client:
            client.post(BASE, json={"task": "Save a comparison brief.", "deliverable": "text_brief"},
                        headers=LOCAL).raise_for_status()
            task = self.await_state(client, "done")
        self.assertEqual(task["outcome"], "partial")
        self.assertIn("NVIDIA returned no reply", task["result"])
        self.assertIn("before its files passed verification", task["result"])
        self.assertIn("Comparison.md", task["result"])

    def test_only_inspected_controls_can_be_used_for_the_observed_action(self):
        target = {"window": 4, "control": "42:5"}
        steps = iter([
            ("list_windows", {}), ("click_control", target), ("inspect_window", {"window": 4}),
            ("type_in_draft", {**target, "text": "Test"}), ("click_control", target),
        ])
        with (
            patch.object(windows, "windows", return_value={4: (5, "Calculator")}),
            patch.object(windows, "inspect", return_value=[{"control": "42:5", "click": True, "type_text": False}]),
            patch.object(windows, "interact", return_value={"complete": True}) as interact,
            self.start_client(steps) as client,
        ):
            client.post(BASE, json={"task": "Click one Calculator button."}, headers=LOCAL).raise_for_status()
            self.await_state(client, "done")
            interact.assert_called_once_with(4, 5, None, "click", "42:5", None)
