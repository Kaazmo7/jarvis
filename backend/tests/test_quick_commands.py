"""Zero-LLM quick commands — pattern matching + registry-safety invariant.

Matching/dispatch is tested in isolation (timers_tool/ha_tool monkeypatched to
async fakes, same convention as test_agent_approval.py's tool monkeypatches)
so these stay fast and don't touch real timers or HTTP. tools/timers.py
itself already has direct coverage (test_timers.py); tools/homeassistant.py's
network calls are out of pytest scope per Phase 14, same as the rest of that
module.
"""
import agent
import quick_commands


def _recorder(ret="ok"):
    """An async fake that records every call's args and returns `ret`."""
    calls = []

    async def fake(*args):
        calls.append(args)
        return ret

    fake.calls = calls
    return fake


# --- Registry-safety invariant --------------------------------------------
# This whole module exists to bypass the approval state machine and the taint
# gate, so every tool name it can produce MUST stay ungated and remote-allowed
# in tool_registry.py — enforced here rather than at runtime.

_QUICK_TOOL_NAMES = {"set_timer", "cancel_timer", "list_timers", "control_device", "spotify_play"}


def test_quick_command_tools_stay_ungated_and_remote_allowed():
    assert _QUICK_TOOL_NAMES.isdisjoint(agent._APPROVAL_REQUIRED)
    assert _QUICK_TOOL_NAMES.isdisjoint(agent._REMOTE_BLOCKED)


# --- Timer set ---------------------------------------------------------------


async def test_slash_timer_with_unit(monkeypatch):
    fake = _recorder()
    monkeypatch.setattr(quick_commands.timers_tool, "set_timer", fake)
    result = await quick_commands.match_and_run("/timer 5 minutes")
    assert result.tool_name == "set_timer"
    assert fake.calls == [(300, "")]


async def test_slash_timer_bare_number_defaults_to_minutes(monkeypatch):
    fake = _recorder()
    monkeypatch.setattr(quick_commands.timers_tool, "set_timer", fake)
    await quick_commands.match_and_run("/timer 5")
    assert fake.calls == [(300, "")]


async def test_slash_timer_with_label(monkeypatch):
    fake = _recorder()
    monkeypatch.setattr(quick_commands.timers_tool, "set_timer", fake)
    await quick_commands.match_and_run("/timer 10 minutes for pasta")
    assert fake.calls == [(600, "pasta")]


async def test_natural_set_a_timer_for_duration(monkeypatch):
    fake = _recorder()
    monkeypatch.setattr(quick_commands.timers_tool, "set_timer", fake)
    result = await quick_commands.match_and_run("set a timer for 5 minutes")
    assert result is not None
    assert fake.calls == [(300, "")]


async def test_natural_set_a_duration_timer(monkeypatch):
    fake = _recorder()
    monkeypatch.setattr(quick_commands.timers_tool, "set_timer", fake)
    await quick_commands.match_and_run("set a 20 minute timer for the oven")
    assert fake.calls == [(1200, "the oven")]


async def test_natural_seconds_and_hours(monkeypatch):
    fake = _recorder()
    monkeypatch.setattr(quick_commands.timers_tool, "set_timer", fake)
    await quick_commands.match_and_run("set a timer for 90 seconds")
    await quick_commands.match_and_run("set a timer for 2 hours")
    assert fake.calls == [(90, ""), (7200, "")]


async def test_plain_sentence_without_timer_word_does_not_match():
    assert await quick_commands.match_and_run("what's 5 minutes from now") is None


# --- Timer list/cancel ------------------------------------------------------


async def test_slash_timers_list(monkeypatch):
    fake = _recorder(ret="No active timers.")
    monkeypatch.setattr(quick_commands.timers_tool, "list_timers", fake)
    result = await quick_commands.match_and_run("/timers")
    assert result.tool_name == "list_timers"
    assert result.reply == "No active timers."


async def test_natural_list_timers(monkeypatch):
    fake = _recorder(ret="1 active.")
    monkeypatch.setattr(quick_commands.timers_tool, "list_timers", fake)
    result = await quick_commands.match_and_run("what timers are running")
    assert result.reply == "1 active."


async def test_cancel_timer_by_id(monkeypatch):
    fake = _recorder(ret="cancelled")
    monkeypatch.setattr(quick_commands.timers_tool, "cancel_timer", fake)
    result = await quick_commands.match_and_run("cancel timer 3")
    assert result.tool_name == "cancel_timer"
    assert fake.calls == [(3,)]


# --- Lights ------------------------------------------------------------------


async def test_slash_lights_off(monkeypatch):
    fake = _recorder(ret="done")
    monkeypatch.setattr(quick_commands.ha_tool, "find_and_control", fake)
    result = await quick_commands.match_and_run("/lights off")
    assert result.tool_name == "control_device"
    assert fake.calls == [(None, "off")]


async def test_natural_turn_off_the_lights(monkeypatch):
    fake = _recorder(ret="done")
    monkeypatch.setattr(quick_commands.ha_tool, "find_and_control", fake)
    await quick_commands.match_and_run("turn off the lights")
    assert fake.calls == [(None, "off")]


async def test_natural_turn_on_named_lights(monkeypatch):
    fake = _recorder(ret="done")
    monkeypatch.setattr(quick_commands.ha_tool, "find_and_control", fake)
    await quick_commands.match_and_run("turn on the kitchen lights")
    assert fake.calls == [("kitchen", "on")]


async def test_natural_turn_the_lights_off_word_order(monkeypatch):
    fake = _recorder(ret="done")
    monkeypatch.setattr(quick_commands.ha_tool, "find_and_control", fake)
    await quick_commands.match_and_run("turn the living room lights off")
    assert fake.calls == [("living room", "off")]


async def test_bare_lights_off(monkeypatch):
    fake = _recorder(ret="done")
    monkeypatch.setattr(quick_commands.ha_tool, "find_and_control", fake)
    await quick_commands.match_and_run("lights off")
    assert fake.calls == [(None, "off")]


# --- No match / falls through -----------------------------------------------


async def test_unrelated_message_does_not_match():
    assert await quick_commands.match_and_run("what's the weather like") is None


async def test_empty_message_does_not_match():
    assert await quick_commands.match_and_run("   ") is None
