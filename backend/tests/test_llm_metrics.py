"""Milestone AO — the completion wrapper (llm.py) and the eval scorer.

Model-free: the wrapper is driven with faked litellm responses/errors, and the
eval scorer is graded against canned transcripts. The live-model half (run_evals
against Ollama) is exercised by the CLI, not here.
"""
from dataclasses import dataclass

import litellm
import pytest
from fastapi.testclient import TestClient

import main
import llm
import memory
from auth import create_access_token
from config import get_settings
from evals import run_evals
from tests.conftest import make_text_response, make_tool_call_response


@dataclass
class _Usage:
    prompt_tokens: int
    completion_tokens: int


@dataclass
class _Msg:
    content: str | None = None
    tool_calls: list | None = None


@dataclass
class _Choice:
    message: _Msg


@dataclass
class _Resp:
    choices: list
    usage: _Usage | None = None


def _resp_with_usage(prompt=12, completion=7):
    return _Resp(choices=[_Choice(message=_Msg(content="hi"))], usage=_Usage(prompt, completion))


# --- acomplete: records a metrics row ----------------------------------------


async def test_acomplete_records_metric_from_usage(isolated_db, monkeypatch):
    async def _fake(**kwargs):
        return _resp_with_usage(prompt=100, completion=25)

    monkeypatch.setattr(litellm, "acompletion", _fake)

    resp = await llm.acomplete({"model": "test-model"}, "chat")
    assert resp.usage.prompt_tokens == 100  # response returned unchanged

    rows = await memory.get_recent_llm_metrics()
    assert len(rows) == 1
    row = rows[0]
    assert row["context"] == "chat"
    assert row["model"] == "test-model"
    assert row["prompt_tokens"] == 100
    assert row["completion_tokens"] == 25
    assert row["retried"] == 0
    assert row["latency_ms"] >= 0


async def test_acomplete_records_latency_only_without_usage(isolated_db, monkeypatch):
    async def _fake(**kwargs):
        return _Resp(choices=[_Choice(message=_Msg(content="hi"))], usage=None)

    monkeypatch.setattr(litellm, "acompletion", _fake)
    await llm.acomplete({"model": "m"}, "monitor")

    row = (await memory.get_recent_llm_metrics())[0]
    assert row["prompt_tokens"] is None and row["completion_tokens"] is None


# --- acomplete: one transient retry ------------------------------------------


async def test_acomplete_retries_once_then_succeeds(isolated_db, monkeypatch):
    calls = {"n": 0}

    async def _flaky(**kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise litellm.APIConnectionError(message="refused", llm_provider="ollama", model="m")
        return _resp_with_usage()

    monkeypatch.setattr(litellm, "acompletion", _flaky)
    monkeypatch.setattr(llm, "_RETRY_BACKOFF_SECONDS", 0)

    resp = await llm.acomplete({"model": "m"}, "chat")
    assert calls["n"] == 2  # failed once, retried once
    assert resp.usage is not None

    row = (await memory.get_recent_llm_metrics())[0]
    assert row["retried"] == 1


async def test_acomplete_reraises_after_second_failure(isolated_db, monkeypatch):
    async def _always_fail(**kwargs):
        raise litellm.APIConnectionError(message="down", llm_provider="ollama", model="m")

    monkeypatch.setattr(litellm, "acompletion", _always_fail)
    monkeypatch.setattr(llm, "_RETRY_BACKOFF_SECONDS", 0)

    with pytest.raises(litellm.APIConnectionError):
        await llm.acomplete({"model": "m"}, "chat")

    # Still records a row (retried=1) so a persistently-down provider is visible.
    row = (await memory.get_recent_llm_metrics())[0]
    assert row["retried"] == 1


async def test_acomplete_does_not_retry_non_transient(isolated_db, monkeypatch):
    calls = {"n": 0}

    async def _bad_request(**kwargs):
        calls["n"] += 1
        raise litellm.BadRequestError(message="nope", model="m", llm_provider="ollama")

    monkeypatch.setattr(litellm, "acompletion", _bad_request)

    with pytest.raises(litellm.BadRequestError):
        await llm.acomplete({"model": "m"}, "chat")
    assert calls["n"] == 1  # not retried


# --- astream: timing metric, no retry ----------------------------------------


async def test_astream_records_metric_after_stream(isolated_db, monkeypatch):
    @dataclass
    class _Chunk:
        choices: list
        usage: _Usage | None = None

    async def _fake_stream(**kwargs):
        async def _gen():
            yield _Chunk(choices=[], usage=None)
            yield _Chunk(choices=[], usage=_Usage(30, 5))  # final chunk carries usage
        return _gen()

    monkeypatch.setattr(litellm, "acompletion", _fake_stream)

    stream = await llm.astream({"model": "m"}, "stream")
    chunks = [c async for c in stream]
    assert len(chunks) == 2

    row = (await memory.get_recent_llm_metrics())[0]
    assert row["context"] == "stream"
    assert row["prompt_tokens"] == 30 and row["completion_tokens"] == 5
    assert row["retried"] == 0


# --- eval scorer (model-free) ------------------------------------------------


def test_chosen_tool_extracts_first_tool_call():
    resp = make_tool_call_response("read_page", {"url": "https://x.com"})
    assert run_evals.chosen_tool(resp) == "read_page"


def test_chosen_tool_none_for_text_reply():
    assert run_evals.chosen_tool(make_text_response("Just chatting, sir.")) is None


def test_grade_scores_canned_transcript():
    # Right tool.
    assert run_evals.grade("read_page", "read_page") is True
    # Wrong tool.
    assert run_evals.grade("web_search", "read_page") is False
    # Expected no tool, got none.
    assert run_evals.grade("none", None) is True
    # Expected no tool, but a tool fired.
    assert run_evals.grade("none", "web_search") is False


def test_dataset_loads_and_is_well_formed():
    cases = run_evals.load_cases()
    assert len(cases) >= 20
    for c in cases:
        assert c["prompt"] and c["expected"]


# --- /metrics/llm endpoint ---------------------------------------------------


def _auth():
    return {"Authorization": f"Bearer {create_access_token(get_settings())}"}


def test_metrics_llm_endpoint_aggregates():
    import asyncio

    with TestClient(main.app) as client:
        assert client.get("/metrics/llm").status_code == 401  # auth required

        asyncio.run(memory.record_llm_metric("chat", "m", 100, 10, 5, retried=0))
        asyncio.run(memory.record_llm_metric("chat", "m", 300, 20, 8, retried=1))
        asyncio.run(memory.record_llm_metric("task", "m", 50, None, None, retried=0))

        body = client.get("/metrics/llm", headers=_auth()).json()
        assert len(body["recent"]) == 3
        assert body["contexts"]["chat"]["calls"] == 2
        assert body["contexts"]["chat"]["retries"] == 1
        assert body["contexts"]["chat"]["avg_latency_ms"] == 200
        assert body["contexts"]["chat"]["p95_latency_ms"] == 300
        # tokens: (10+5) + (20+8) from chat, None-safe from task
        assert body["tokens"]["total"] == 43
