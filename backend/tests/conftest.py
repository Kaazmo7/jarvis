import asyncio
import json
from dataclasses import dataclass

import litellm
import pytest

import agent
import config
import heartbeat
import llm
import local_voice
import main
import memory
import sleep_memory
import voice


@pytest.fixture(autouse=True)
def stub_wakeword(monkeypatch):
    """The openwakeword model files are runtime downloads (present on dev
    machines, absent in CI) — no test needs the real model, and device.py's
    announce path calls reset_wakeword unconditionally. Tests that exercise
    wake behavior monkeypatch their own values over these."""
    monkeypatch.setattr(voice, "predict_wakeword", lambda samples: 0.0)
    monkeypatch.setattr(voice, "reset_wakeword", lambda: None)


@dataclass
class FakeFunction:
    name: str
    arguments: str


@dataclass
class FakeToolCall:
    id: str
    function: FakeFunction


@dataclass
class FakeMessage:
    content: str | None = None
    tool_calls: list[FakeToolCall] | None = None


@dataclass
class FakeChoice:
    message: FakeMessage


@dataclass
class FakeResponse:
    choices: list[FakeChoice]


def make_text_response(text: str) -> FakeResponse:
    return FakeResponse(choices=[FakeChoice(message=FakeMessage(content=text))])


def make_tool_call_response(name: str, arguments: dict, call_id: str = "call_1") -> FakeResponse:
    tc = FakeToolCall(id=call_id, function=FakeFunction(name=name, arguments=json.dumps(arguments)))
    return FakeResponse(choices=[FakeChoice(message=FakeMessage(content=None, tool_calls=[tc]))])


# Streaming shapes (Milestone K — the device voice path consumes stream_chat,
# so fake_acompletion must also answer stream=True calls). The same queued
# FakeResponses are converted to delta chunks on the fly.
@dataclass
class FakeToolCallDelta:
    index: int
    id: str
    function: FakeFunction


@dataclass
class FakeDelta:
    content: str | None = None
    tool_calls: list[FakeToolCallDelta] | None = None


@dataclass
class FakeStreamChoice:
    delta: FakeDelta


@dataclass
class FakeStreamChunk:
    choices: list[FakeStreamChoice]


async def _response_as_stream(response: FakeResponse):
    msg = response.choices[0].message
    if msg.tool_calls:
        for i, tc in enumerate(msg.tool_calls):
            delta = FakeDelta(tool_calls=[FakeToolCallDelta(index=i, id=tc.id, function=tc.function)])
            yield FakeStreamChunk(choices=[FakeStreamChoice(delta=delta)])
        return
    content = msg.content or ""
    # Two chunks so _stream_rounds' accumulation is actually exercised.
    mid = len(content) // 2
    for part in (content[:mid], content[mid:]):
        if part:
            yield FakeStreamChunk(choices=[FakeStreamChoice(delta=FakeDelta(content=part))])


@pytest.fixture
def fake_acompletion(monkeypatch):
    responses = []
    calls = []

    async def _fake(**kwargs):
        calls.append(kwargs)
        if not responses:
            raise AssertionError("fake_acompletion called more times than responses were queued")
        response = responses.pop(0)
        if kwargs.get("stream"):
            return _response_as_stream(response)
        return response

    monkeypatch.setattr(litellm, "acompletion", _fake)
    _fake.responses = responses
    _fake.calls = calls
    return _fake


@pytest.fixture(autouse=True)
async def isolated_db(tmp_path, monkeypatch):
    # llm_provider is pinned so the suite behaves the same with and without a
    # developer .env (CI has none; the default provider is claude, which
    # changes vision-model resolution and the ollama-only request kwargs).
    test_settings = config.Settings(db_path=str(tmp_path / "test.db"), llm_provider="ollama")
    monkeypatch.setattr(config, "get_settings", lambda: test_settings)
    monkeypatch.setattr(memory, "get_settings", lambda: test_settings)
    monkeypatch.setattr(agent, "get_settings", lambda: test_settings)
    monkeypatch.setattr(llm, "get_settings", lambda: test_settings)
    monkeypatch.setattr(sleep_memory, "get_settings", lambda: test_settings)
    monkeypatch.setattr(heartbeat, "get_settings", lambda: test_settings)
    await memory.init_db()
    yield test_settings


@pytest.fixture(autouse=True)
def no_local_voice(monkeypatch):
    """main.py's lifespan starts local_voice.run() when LOCAL_VOICE_ENABLED is
    set in the real .env (main captured the unpatched get_settings at import, so
    isolated_db can't turn it off). That opens the real microphone and shares the
    process-global wake-word model — under TestClient it hangs the suite. Replace
    the loop with a no-op so tests never touch audio hardware."""
    async def _noop(*args, **kwargs):
        return

    monkeypatch.setattr(local_voice, "run", _noop)
    yield


@pytest.fixture(autouse=True)
def no_sleep_memory_loop(monkeypatch):
    """Same lifespan-under-real-settings leak as local_voice/backup above —
    if the real .env ever enables SLEEP_MEMORY_ENABLED, TestClient tests would
    start the idle loop against the patched-away fake LLM. No-op the loop;
    the pass functions themselves stay real for test_sleep_memory.py."""
    async def _noop(*args, **kwargs):
        return

    monkeypatch.setattr(sleep_memory, "run", _noop)
    yield


@pytest.fixture(autouse=True)
def no_heartbeat_loop(monkeypatch):
    """Same reasoning as no_sleep_memory_loop, for HEARTBEAT_ENABLED. run_once
    and _heartbeat_turn stay real for test_heartbeat.py."""
    async def _noop(*args, **kwargs):
        return

    monkeypatch.setattr(heartbeat, "run", _noop)
    yield


@pytest.fixture(autouse=True)
def no_backup_loop(monkeypatch):
    """lifespan starts _backup_loop() under the real (unpatched) settings — same
    leak as local_voice above — so under TestClient it would snapshot the real
    jarvis.db into backend/backups/. Replace the loop with a no-op so tests never
    touch real files. (memory.backup_db itself stays real for its direct tests.)"""
    async def _noop():
        return

    monkeypatch.setattr(main, "_backup_loop", _noop)
    yield


@pytest.fixture(autouse=True)
def no_auto_title(request, monkeypatch):
    """Milestone BA — _maybe_title runs once per fresh session at the end of its
    first exchange, which would consume queued fake_acompletion responses and
    skew call-count assertions all over the suite. No-op it everywhere except
    tests marked real_title (test_sessions.py exercises the real thing)."""
    if "real_title" in request.keywords:
        yield
        return

    async def _noop(*args, **kwargs):
        return

    monkeypatch.setattr(agent, "_maybe_title", _noop)
    yield


@pytest.fixture(autouse=True)
def clear_pending():
    agent._PENDING.clear()
    agent._SCREEN_WATCH = None
    agent._SYSTEM_WATCH = None
    # Milestone AU — a fresh turn lock per test: one bound to a previous test's
    # (closed) event loop, or left held by a deliberately-abandoned generator,
    # must never leak into the next test.
    agent._TURN_LOCK = asyncio.Lock()
    yield
    agent._PENDING.clear()
    agent._SCREEN_WATCH = None
    agent._SYSTEM_WATCH = None
    agent._TURN_LOCK = asyncio.Lock()
