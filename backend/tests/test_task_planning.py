"""Milestone AS — agent self-planning (update_plan / the TodoWrite pattern).

Model-free (Phase 14 convention): the autonomous task loop is driven with a
scripted fake `llm.acomplete`, so these assert the plumbing — plan recorded on
task state, rendered into the result, gated by the flag, kept out of interactive
chat — never model quality (that's the live eval harness, run_task_planning_evals).
"""
import json
from dataclasses import dataclass

import config
import llm
import agent


# --- scripted-model scaffolding ----------------------------------------------


@dataclass
class _Fn:
    name: str
    arguments: str


@dataclass
class _TC:
    id: str
    function: _Fn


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


def _tool_call(name: str, args: dict) -> _TC:
    return _TC(id=f"c-{name}", function=_Fn(name=name, arguments=json.dumps(args)))


def _calls(*tcs: _TC) -> _Resp:
    return _Resp(choices=[_Choice(message=_Msg(tool_calls=list(tcs)))])


def _final(text: str) -> _Resp:
    return _Resp(choices=[_Choice(message=_Msg(content=text))])


def _script(monkeypatch, responses: list[_Resp]) -> None:
    it = iter(responses)

    async def _fake(kwargs, context):
        return next(it)

    monkeypatch.setattr(llm, "acomplete", _fake)


def _settings(planning: bool) -> config.Settings:
    return config.Settings(task_planning_enabled=planning)


_STEPS = [
    {"step": "check the weather", "status": "done"},
    {"step": "write the note", "status": "in_progress"},
]


# --- pure rendering ----------------------------------------------------------


def test_render_plan_marks_each_status():
    rendered = agent._render_plan(_STEPS)
    assert rendered == "[x] check the weather\n[~] write the note"


def test_with_plan_is_noop_when_empty():
    # the byte-identical guarantee for a planning-off run: no plan => no suffix
    assert agent._with_plan("all done", []) == "all done"


# --- gating: update_plan never reaches interactive chat -----------------------


def test_update_plan_absent_from_registry_and_chat():
    from tool_registry import TOOL_DEFS

    assert "update_plan" not in TOOL_DEFS
    assert "update_plan" not in {t["function"]["name"] for t in agent._TOOLS}
    offered = {t["function"]["name"] for t in agent._select_tools("make a plan to do X then Y")}
    assert "update_plan" not in offered


# --- flag on: plan is recorded, rendered into the result, traced -------------


async def test_plan_recorded_and_appended_to_report(monkeypatch):
    _script(monkeypatch, [
        _calls(_tool_call("update_plan", {"steps": _STEPS})),
        _final("Summary: did the thing."),
    ])
    trace: list[str] = []
    report = await agent._autonomous_task_loop("do a two-step thing", _settings(True), trace)

    assert report.startswith("Summary: did the thing.")
    assert "Plan:\n[x] check the weather\n[~] write the note" in report
    assert trace == ["update_plan"]


async def test_trace_records_every_tool_call(monkeypatch):
    async def _stub(name, args):
        return "OK"

    monkeypatch.setattr(agent, "_run_tool", _stub)
    _script(monkeypatch, [
        _calls(_tool_call("update_plan", {"steps": _STEPS}), _tool_call("get_weather", {})),
        _final("done"),
    ])
    trace: list[str] = []
    await agent._autonomous_task_loop("goal", _settings(True), trace)
    assert trace == ["update_plan", "get_weather"]


# --- flag off: byte-identical, and update_plan is not treated as a plan -------


async def test_planning_off_leaves_report_unchanged(monkeypatch):
    _script(monkeypatch, [_final("plain summary")])
    report = await agent._autonomous_task_loop("trivial goal", _settings(False))
    assert report == "plain summary"  # no "Plan:" suffix


async def test_planning_off_does_not_handle_update_plan(monkeypatch):
    # with the flag off a hallucinated update_plan is an ordinary (unknown) tool
    # call routed to _run_tool, never the plan branch — so no plan suffix appears.
    calls: list[str] = []

    async def _stub(name, args):
        calls.append(name)
        return "unknown tool"

    monkeypatch.setattr(agent, "_run_tool", _stub)
    _script(monkeypatch, [
        _calls(_tool_call("update_plan", {"steps": _STEPS})),
        _final("summary"),
    ])
    report = await agent._autonomous_task_loop("goal", _settings(False))
    assert report == "summary"
    assert calls == ["update_plan"]  # went to _run_tool, not the plan branch
