import json
from dataclasses import dataclass

import litellm
import pytest

import agent
import config
import memory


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


@pytest.fixture
def fake_acompletion(monkeypatch):
    responses = []
    calls = []

    async def _fake(**kwargs):
        calls.append(kwargs)
        if not responses:
            raise AssertionError("fake_acompletion called more times than responses were queued")
        return responses.pop(0)

    monkeypatch.setattr(litellm, "acompletion", _fake)
    _fake.responses = responses
    _fake.calls = calls
    return _fake


@pytest.fixture(autouse=True)
async def isolated_db(tmp_path, monkeypatch):
    test_settings = config.Settings(db_path=str(tmp_path / "test.db"))
    monkeypatch.setattr(config, "get_settings", lambda: test_settings)
    monkeypatch.setattr(memory, "get_settings", lambda: test_settings)
    monkeypatch.setattr(agent, "get_settings", lambda: test_settings)
    await memory.init_db()
    yield test_settings


@pytest.fixture(autouse=True)
def clear_pending():
    agent._PENDING.clear()
    agent._SCREEN_WATCH = None
    agent._SYSTEM_WATCH = None
    yield
    agent._PENDING.clear()
    agent._SCREEN_WATCH = None
    agent._SYSTEM_WATCH = None
