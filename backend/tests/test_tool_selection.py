"""Milestone G — context-gated tool exposure.

Pure-function tests for agent._select_tools / _gate_text: no model, no DB, fully
deterministic (fits Phase 14's convention that logic gets tested, tools don't).
"""
import agent


def _names(tools):
    return {t["function"]["name"] for t in tools}


def test_registry_integrity():
    """Every offerable tool is placed in exactly one bucket, every listed tool
    name really exists in _TOOLS, and core/groups don't overlap — guards against
    typos and drift as tools are added."""
    all_tool_names = _names(agent._TOOLS)

    grouped = list(agent._CORE_TOOLS)
    for spec in agent._TOOL_GROUPS.values():
        grouped.extend(spec["tools"])

    # no name appears in two buckets
    assert len(grouped) == len(set(grouped)), "a tool is in more than one bucket"
    # every bucketed name is a real tool
    assert set(grouped) <= all_tool_names, set(grouped) - all_tool_names
    # every real tool is reachable (no orphan that can never be offered)
    assert all_tool_names <= set(grouped), all_tool_names - set(grouped)


def test_generic_query_offers_core_only():
    tools = _names(agent._select_tools("what is the capital of France"))
    assert tools == agent._CORE_TOOLS


def test_core_always_present():
    tools = _names(agent._select_tools("play some music"))
    assert agent._CORE_TOOLS <= tools
    assert "run_task" in tools  # run_task lives in core


def test_email_query_gates_email_group():
    tools = _names(agent._select_tools("check my email inbox"))
    assert {"list_inbox", "read_email", "draft_email", "send_email"} <= tools
    # unrelated groups stay out — this is the whole point
    assert "spotify_play" not in tools
    assert "github_list_prs" not in tools


def test_spotify_query_gates_spotify_group():
    tools = _names(agent._select_tools("play some music"))
    assert "spotify_play" in tools
    assert "list_inbox" not in tools


def test_smart_home_query_gates_smart_home_group():
    tools = _names(agent._select_tools("turn off the living room lights"))
    assert {"list_devices", "control_device"} <= tools
    assert "spotify_play" not in tools


def test_whole_word_matching_avoids_false_positives():
    # 'art' is a spotify-adjacent... no — 'art' is an image keyword; it must not
    # fire on 'start'. 'pr' (github) must not fire on 'prepare'.
    tools = _names(agent._select_tools("start to prepare dinner"))
    assert "generate_image" not in tools
    assert "github_list_prs" not in tools
    assert tools == agent._CORE_TOOLS


def test_multiword_keyword_matches_as_substring():
    tools = _names(agent._select_tools("open a pull request please"))
    assert "github_create_issue" in tools


def test_gate_window_keeps_prior_group_warm():
    # Setup turn triggered email; the follow-up has no email keyword of its own.
    history = [
        {"role": "user", "content": "check my email inbox"},
        {"role": "assistant", "content": "You have 3 messages."},
    ]
    text = agent._gate_text("reply to the first one", history)
    tools = _names(agent._select_tools(text))
    assert {"draft_email", "send_email"} <= tools


def test_gate_text_ignores_non_string_history_content():
    # image turns store list content; must not crash the join
    history = [{"role": "user", "content": [{"type": "text", "text": "x"}]}]
    assert agent._gate_text("hello", history) == "hello"
