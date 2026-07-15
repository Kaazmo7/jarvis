"""Milestone AH — skills library (markdown procedural memory).
Milestone AW — slash-command expansion + the GET /skills route.

Pure-logic, model-free (Phase 14 convention). SKILLS_DIR is redirected to a
tmp dir so tests never touch the real skills folder.
"""
import pytest
from fastapi.testclient import TestClient

import agent
import main
import memory
import skills
from auth import create_access_token
from config import get_settings
from tests.conftest import make_text_response


@pytest.fixture(autouse=True)
def tmp_skills_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(skills, "SKILLS_DIR", tmp_path / "skills")


async def test_write_then_read():
    msg = await skills.write_skill("Weekly Summary", "How I like my weekly summary\n\nStep 1: gather spending.")
    assert "Saved" in msg and "weekly-summary" in msg
    content = await skills.read_skill("weekly-summary")
    assert "Step 1: gather spending." in content


async def test_read_accepts_unslugged_name():
    await skills.write_skill("File Rent", "Steps to file rent\n\n1. open the portal")
    # the model may pass the display name; read_skill slugs it the same way write did
    assert "open the portal" in await skills.read_skill("File Rent")


async def test_write_updates_existing():
    await skills.write_skill("x", "first line\nold body")
    msg = await skills.write_skill("x", "first line\nnew body")
    assert "Updated" in msg
    assert "new body" in await skills.read_skill("x")


async def test_list_and_prompt_section():
    await skills.write_skill("File Rent", "Steps to file rent each month\n\n1. ...")
    listing = await skills.list_skills()
    assert "file-rent" in listing
    assert "Steps to file rent each month" in listing

    section = skills.skills_prompt_section()
    assert "file-rent" in section
    assert "read_skill" in section
    assert skills.has_skills() is True


async def test_description_strips_heading_marker():
    await skills.write_skill("h", "# When the user asks for X\nbody")
    assert "When the user asks for X" in await skills.list_skills()


async def test_read_missing_skill():
    assert "No skill named" in await skills.read_skill("nope")


async def test_empty_state():
    assert await skills.list_skills() == "No skills saved yet."
    assert skills.skills_prompt_section() == ""
    assert skills.has_skills() is False


async def test_invalid_name_rejected():
    assert "Invalid" in await skills.write_skill("!!!", "x")


def test_slug():
    assert skills._slug("Weekly Summary!") == "weekly-summary"
    assert skills._slug("  My__Cool  Skill ") == "my-cool-skill"
    assert skills._slug("../../etc/passwd") == "etcpasswd"  # no traversal


def test_registry_gating():
    """read_skill is a core (always-offered) tool; write_skill is approval-gated
    and remote-blocked (its first line lands in every system prompt)."""
    assert "read_skill" in agent._CORE_TOOLS
    assert "write_skill" in agent._APPROVAL_REQUIRED
    assert "write_skill" in agent._REMOTE_BLOCKED


# --- Milestone AW — slash-command expansion + GET /skills ---------------------


async def test_expand_slash_injects_body_and_args():
    await skills.write_skill("Weekly Summary", "How I like my weekly summary\n\nStep 1: gather spending.")
    expanded = skills.expand_slash("/weekly-summary keep it short")
    assert expanded is not None
    assert "Step 1: gather spending." in expanded
    assert "keep it short" in expanded


async def test_expand_slash_head_is_slugged():
    await skills.write_skill("Weekly Summary", "desc\n\nsteps")
    # manual typing may differ in case/underscores; the head slugs like write did
    assert skills.expand_slash("/Weekly_Summary") is not None


async def test_expand_slash_non_matches_return_none():
    await skills.write_skill("x", "desc\n\nsteps")
    assert skills.expand_slash("hello there") is None
    assert skills.expand_slash("/nope") is None
    assert skills.expand_slash("/") is None
    assert skills.expand_slash("/!!!") is None


async def test_slash_chat_expands_for_llm_but_history_keeps_slash_text(fake_acompletion):
    await skills.write_skill("File Rent", "Steps to file rent\n\n1. open the portal")
    fake_acompletion.responses.append(make_text_response("Done, sir."))

    await agent.chat("/file-rent for June", session_id="slash-test")

    sent = fake_acompletion.calls[0]["messages"][-1]["content"]
    assert "1. open the portal" in sent
    assert "for June" in sent
    history = await memory.get_history("slash-test")
    assert history[0] == {"role": "user", "content": "/file-rent for June"}


def test_skills_route_rejects_missing_token():
    with TestClient(main.app) as client:
        assert client.get("/skills").status_code == 401


async def test_skills_route_lists_seeded_skills():
    await skills.write_skill("File Rent", "Steps to file rent each month\n\n1. ...")
    headers = {"Authorization": f"Bearer {create_access_token(get_settings())}"}
    with TestClient(main.app) as client:
        resp = client.get("/skills", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["skills"] == [
        {"name": "file-rent", "description": "Steps to file rent each month"}
    ]


def test_skill_group_gated_by_keyword():
    gated = {t["function"]["name"] for t in agent._select_tools("save this as a skill")}
    assert {"list_skills", "write_skill"} <= gated
    # a generic turn does not offer the management tools, but read_skill (core) is always there
    generic = {t["function"]["name"] for t in agent._select_tools("what is the capital of France")}
    assert "write_skill" not in generic
    assert "read_skill" in generic
