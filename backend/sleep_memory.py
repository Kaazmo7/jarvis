"""Milestone AF — sleep-time memory consolidation (Letta pattern).

Memory maintenance that runs only when Jarvis is idle, so a minutes-long CPU
completion costs nothing the user notices. Three no-tools passes (the
_maybe_summarize trick — plain completions sidestep the local model's
tool-calling flakiness):

- consolidate_facts: merge near-duplicate facts, conservatively — the model
  returns the full revised set, suspicious shrinkage is rejected, and every
  applied change is logged to the audit log (never a silent delete).
- rewrite_summary: rewrite the rolling summary for coherence (the hot-path
  summarizer in agent._maybe_summarize only ever appends).
- extract_facts: mine conversation the user never explicitly asked to save
  for durable personal facts, cursor-tracked in the sleep_state table so the
  same messages are never re-mined.

Idleness comes from agent.last_activity() (touched at every chat entry and
tool round, including background tasks), re-checked between passes so a chat
that starts mid-pass stops further work. Fingerprint gates make each pass a
cheap no-op when its input hasn't changed since the last attempt. Off by
default (SLEEP_MEMORY_ENABLED), started from main.py's lifespan like the
briefing/backup loops. SQLite stays the source of truth; export_memory_md
stays the window.
"""
import asyncio
import json
import logging
import time

import litellm

import agent
import memory
from config import Settings, get_settings

log = logging.getLogger(__name__)

_CHECK_INTERVAL_SECONDS = 60
_MIN_NEW_MESSAGES = 4          # extraction: don't mine tiny scraps of conversation
_SUMMARY_REWRITE_MIN_CHARS = 400  # rewrite: short summaries don't need coherence work
_EXTRACTION_CURSOR_KEY = "extraction_cursor"
_SESSION_ID = "main"  # same single-session convention as agent._autonomous_task_loop

# In-process fingerprints so an unchanged input never re-pays a completion
# call (a restart re-running one pass is harmless). A fingerprint is recorded
# after every *attempt* — success, rejection, or parse failure — so a failing
# prompt can't burn a completion every check interval.
_facts_fingerprint: str | None = None
_summary_fingerprint: str | None = None


def _idle_seconds() -> float:
    return time.monotonic() - agent.last_activity()


def _is_idle(settings: Settings) -> bool:
    return _idle_seconds() >= settings.sleep_memory_idle_minutes * 60


async def _complete(settings: Settings, prompt: str) -> str:
    kwargs: dict = {
        "model": agent._resolve_model(settings),
        "messages": [{"role": "user", "content": prompt}],
    }
    if settings.llm_provider == "ollama":
        kwargs["api_base"] = settings.ollama_base_url
        kwargs["think"] = False
        kwargs["keep_alive"] = agent._OLLAMA_KEEP_ALIVE
    response = await litellm.acompletion(**kwargs)
    return response.choices[0].message.content or ""


def _extract_json_object(text: str) -> dict | None:
    """Tolerate code fences / preamble: take the outermost {...} span (same
    approach as the transaction categorizer's [...] extraction)."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


async def consolidate_facts(settings: Settings) -> None:
    global _facts_fingerprint
    facts = await memory.get_facts()
    if len(facts) < 2:
        return
    fingerprint = json.dumps(facts, sort_keys=True)
    if fingerprint == _facts_fingerprint:
        return
    _facts_fingerprint = fingerprint

    lines = "\n".join(f"- {k}: {v}" for k, v in facts.items())
    prompt = (
        "You maintain a small key-value store of long-term facts about one user. "
        "Consolidate the facts below: merge entries that are clearly duplicates or say the "
        "same thing in different words, keeping the clearer key and the more complete value. "
        "Be conservative — when in doubt, keep both entries unchanged. Never drop information.\n\n"
        f"{lines}\n\n"
        'Reply with only a JSON object of the form {"facts": {"key": "value", ...}, '
        '"changes": ["one short line per merge you made"]} containing the FULL revised set. '
        "If nothing needs merging, return the facts unchanged with an empty changes list."
    )
    parsed = _extract_json_object(await _complete(settings, prompt))
    if parsed is None or not isinstance(parsed.get("facts"), dict):
        return
    revised = {str(k): str(v) for k, v in parsed["facts"].items() if str(k).strip()}
    # Conservative bias: an empty or heavily-shrunken result is far more likely
    # model failure than legitimate consolidation — reject it.
    if not revised or len(revised) < len(facts) / 2 or revised == facts:
        return

    for key in facts:
        if key not in revised:
            await memory.forget_fact(key)
    for key, value in revised.items():
        if facts.get(key) != value:
            await memory.save_fact(key, value)
    await memory.export_memory_md(_SESSION_ID)

    changes = [str(c) for c in parsed.get("changes") or []]
    detail = "; ".join(changes[:10]) or f"revised facts: {len(facts)} -> {len(revised)}"
    await memory.log_tool_call("memory_consolidation", "background", detail)
    _facts_fingerprint = json.dumps(revised, sort_keys=True)
    log.info("sleep-memory: consolidated facts (%d -> %d)", len(facts), len(revised))


async def rewrite_summary(settings: Settings) -> None:
    global _summary_fingerprint
    summary = await memory.get_summary(_SESSION_ID)
    if not summary or len(summary) < _SUMMARY_REWRITE_MIN_CHARS:
        return
    if summary == _summary_fingerprint:
        return
    _summary_fingerprint = summary

    prompt = (
        "Rewrite this running conversation summary to be coherent and concise. It has grown "
        "by repeated appending, so merge redundant points and order it sensibly — but preserve "
        "every concrete fact, name, date, and decision it contains. Reply with only the "
        "rewritten summary text itself — no preamble, no commentary.\n\n"
        f"{summary}"
    )
    rewritten = (await _complete(settings, prompt)).strip()
    # Guard against model rambling replacing a good summary: accept only a
    # non-empty result that didn't balloon.
    if not rewritten or len(rewritten) > len(summary) * 1.5:
        return

    cursor = await memory.get_summary_cursor(_SESSION_ID)
    await memory.save_summary(_SESSION_ID, rewritten, cursor)
    await memory.export_memory_md(_SESSION_ID)
    await memory.log_tool_call(
        "summary_rewrite", "background", f"{len(summary)} -> {len(rewritten)} chars"
    )
    _summary_fingerprint = rewritten
    log.info("sleep-memory: rewrote summary (%d -> %d chars)", len(summary), len(rewritten))


async def extract_facts(settings: Settings) -> None:
    cursor = await memory.get_sleep_cursor(_EXTRACTION_CURSOR_KEY)
    messages = await memory.get_messages_since(_SESSION_ID, cursor)
    if len(messages) < _MIN_NEW_MESSAGES:
        return
    facts = await memory.get_facts()

    transcript = "\n".join(f"{m['role']}: {m['content']}" for m in messages)
    existing = ", ".join(facts) or "(none)"
    prompt = (
        "Read this conversation excerpt and extract any DURABLE personal facts about the user "
        "worth remembering long-term — names, preferences, relationships, dates, ongoing plans. "
        "Ignore transient conversation details, questions, and anything the assistant said "
        "about itself. Do not repeat facts already stored under these keys: "
        f"{existing}.\n\n{transcript}\n\n"
        'Reply with only a JSON object mapping a short descriptive key to each fact\'s value, '
        "e.g. {\"sister name\": \"Anna\"}. Return {} if there is nothing worth saving."
    )
    content = await _complete(settings, prompt)
    # Advance the cursor regardless of the outcome — never re-mine the same
    # messages (a missed fact is cheaper than duplicate-fact churn).
    await memory.save_sleep_cursor(_EXTRACTION_CURSOR_KEY, messages[-1]["id"])

    parsed = _extract_json_object(content)
    if not parsed:
        return
    added = []
    for key, value in parsed.items():
        key = str(key).strip()
        if not key or key in facts or not str(value).strip():
            continue
        await memory.save_fact(key, str(value))
        added.append(key)
    if added:
        await memory.export_memory_md(_SESSION_ID)
        await memory.log_tool_call("fact_extraction", "background", f"saved: {', '.join(added)}")
        log.info("sleep-memory: extracted %d new fact(s)", len(added))


async def run_pass(settings: Settings) -> None:
    """One full maintenance pass. Idleness is re-checked before every sub-pass
    so a chat that starts mid-pass stops further work immediately."""
    for sub_pass in (consolidate_facts, rewrite_summary, extract_facts):
        if not _is_idle(settings):
            return
        await sub_pass(settings)


async def run() -> None:
    """Lifespan background task (main.py, gated by SLEEP_MEMORY_ENABLED)."""
    log.info("sleep-time memory consolidation loop started")
    while True:
        try:
            await asyncio.sleep(_CHECK_INTERVAL_SECONDS)
            settings = get_settings()
            if _is_idle(settings):
                await run_pass(settings)
        except asyncio.CancelledError:
            return
        except Exception:
            log.exception("sleep-memory pass failed")
