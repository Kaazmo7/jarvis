"""Milestone W — Telegram bridge: allowlist, remote-origin gating, approval
auto-deny, event forwarding. All pure-logic — telegram._api (the single HTTP
choke point) is faked, the LLM comes from fake_acompletion."""

import agent
import memory
import telegram
import pytest

from tests.conftest import make_text_response, make_tool_call_response


@pytest.fixture(autouse=True)
def telegram_settings(isolated_db, monkeypatch):
    """telegram.py binds get_settings at import like agent/memory do — point it
    at the isolated test settings and give it a token so the code paths run."""
    isolated_db.telegram_bot_token = "test-token"
    monkeypatch.setattr(telegram, "get_settings", lambda: isolated_db)
    return isolated_db


@pytest.fixture
def fake_api(monkeypatch):
    calls = []

    async def _fake(settings, method, payload, timeout=15.0):
        calls.append((method, payload))
        return {"ok": True, "result": []}

    monkeypatch.setattr(telegram, "_api", _fake)
    return calls


def _update(text: str, chat_id: int, update_id: int = 1) -> dict:
    return {"update_id": update_id, "message": {"text": text, "chat": {"id": chat_id}}}


def _sent(calls) -> list[dict]:
    return [payload for method, payload in calls if method == "sendMessage"]


async def test_allowed_chat_gets_reply(fake_api, fake_acompletion, telegram_settings):
    telegram_settings.telegram_chat_id = "42"
    fake_acompletion.responses.append(make_text_response("Hello, sir."))

    await telegram._handle_update(_update("hi", 42), "s")

    sends = _sent(fake_api)
    assert len(sends) == 1
    assert sends[0]["chat_id"] == 42
    assert sends[0]["text"] == "Hello, sir."


async def test_unauthorized_chat_is_ignored(fake_api, fake_acompletion, telegram_settings):
    telegram_settings.telegram_chat_id = "42"
    # No responses queued — fake_acompletion raises if the agent is ever invoked.
    await telegram._handle_update(_update("hi", 99), "s")

    assert _sent(fake_api) == []


async def test_unconfigured_allowlist_sends_hint_not_agent(fake_api, fake_acompletion, telegram_settings):
    telegram_settings.telegram_chat_id = ""

    await telegram._handle_update(_update("hi", 99), "s")

    sends = _sent(fake_api)
    assert len(sends) == 1
    assert "99" in sends[0]["text"]
    assert "TELEGRAM_CHAT_ID" in sends[0]["text"]


async def test_non_text_update_is_ignored(fake_api, fake_acompletion, telegram_settings):
    telegram_settings.telegram_chat_id = "42"
    await telegram._handle_update({"update_id": 1, "message": {"chat": {"id": 42}}}, "s")
    await telegram._handle_update({"update_id": 2}, "s")

    assert _sent(fake_api) == []


async def test_remote_blocked_tool_refused_via_telegram(fake_api, fake_acompletion, telegram_settings):
    telegram_settings.telegram_chat_id = "42"
    fake_acompletion.responses.append(
        make_tool_call_response("run_shell", {"command": "echo hi"}, call_id="call_1")
    )
    fake_acompletion.responses.append(make_text_response("I can't run that remotely, sir."))

    await telegram._handle_update(_update("run echo hi", 42), "s")

    sends = _sent(fake_api)
    assert len(sends) == 1
    assert sends[0]["text"] == "I can't run that remotely, sir."
    assert len(agent._PENDING) == 0

    entries = await memory.get_audit_log()
    assert any(e["tool"] == "run_shell" and e["status"] == "blocked-remote" for e in entries)


async def test_approval_gated_tool_auto_denied(fake_api, fake_acompletion, telegram_settings):
    telegram_settings.telegram_chat_id = "42"
    # send_email is approval-gated but not remote-blocked: over Telegram there
    # is no approve/deny UI, so it must auto-deny and fold the description in.
    fake_acompletion.responses.append(
        make_tool_call_response("send_email", {"draft_id": "d1"}, call_id="call_1")
    )
    fake_acompletion.responses.append(make_text_response("Understood."))

    await telegram._handle_update(_update("send that email", 42), "s")

    sends = _sent(fake_api)
    assert len(sends) == 1
    assert sends[0]["text"].startswith("That required approval I can't request over Telegram:")
    assert sends[0]["text"].endswith("Understood.")
    assert len(agent._PENDING) == 0


async def test_event_forwarder_formats_deliverables(fake_api, telegram_settings):
    telegram_settings.telegram_chat_id = "42"

    await telegram._forwarder.send_json({"type": "reminder", "id": 1, "message": "stand up", "fire_at": "x"})
    await telegram._forwarder.send_json({"type": "unknown_kind", "id": 2})

    sends = _sent(fake_api)
    assert len(sends) == 1  # unknown event types are skipped, not dumped raw
    assert sends[0]["chat_id"] == "42"
    assert sends[0]["text"] == "Reminder: stand up"


async def test_event_forwarder_noop_without_chat_id(fake_api, telegram_settings):
    telegram_settings.telegram_chat_id = ""
    await telegram._forwarder.send_json({"type": "reminder", "id": 1, "message": "stand up", "fire_at": "x"})
    assert _sent(fake_api) == []


async def test_long_reply_is_split(fake_api, telegram_settings):
    text = "a" * (telegram._MAX_MESSAGE_CHARS * 2 + 5)
    await telegram._send_message(telegram_settings, 42, text)

    sends = _sent(fake_api)
    assert len(sends) == 3
    assert "".join(s["text"] for s in sends) == text
