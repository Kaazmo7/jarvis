"""Milestone AG — heartbeat loop (open-ended proactivity, OpenClaw pattern).

Distinct from fixed-prompt scheduling: a periodic agent turn reads a small
user-editable checklist and decides FOR ITSELF whether anything needs
attention. The checklist lives in a normal note titled "heartbeat checklist"
(editable via chat — "add X to my heartbeat checklist note" — or any future
notes UI); no note, or an empty one, means the loop idles (the
idle-until-configured convention).

The turn is its own mini tool loop (the evaluate_condition /
_autonomous_task_loop shape), NOT agent.chat(): it must never write
conversation history (an OK heartbeat is silently dropped), and it offers
only ungated tools — a background check can never sit blocked on an approval
prompt. Milestone AI's taint gate applies in refuse mode, same as the
autonomous task loop.

If the model replies with the HEARTBEAT_OK sentinel (checked by containment —
local models are sloppy about replying with exactly one token), nothing
happens. Anything else is delivered as a due-now reminder + events.notify(),
the same alert path the screen/system monitors use — which already reaches
the HUD, display devices, and Telegram with zero new event plumbing.

Deliberately does NOT touch agent.touch_activity(): a heartbeat interval at
or below the sleep-memory idle threshold would otherwise keep the
sleep-memory loop (Milestone AF) permanently "active". The two loops
contending for one Ollama occasionally is harmless — requests just queue.
"""
import asyncio
import json
import logging
from datetime import datetime

import litellm

import agent
import events
import memory
from config import Settings, get_settings

log = logging.getLogger(__name__)

CHECKLIST_NOTE_TITLE = "heartbeat checklist"
_SENTINEL = "HEARTBEAT_OK"
_MAX_ROUNDS = 6  # same budget as chat turns — a checklist needs a few tool calls, not 20


async def _get_checklist() -> str | None:
    """Case-insensitive lookup of the reserved note title."""
    for note in await memory.list_notes():
        if note["title"].strip().lower() == CHECKLIST_NOTE_TITLE:
            return await memory.read_note(note["title"])
    return None


async def _heartbeat_turn(checklist: str, settings: Settings) -> str:
    excluded = agent._APPROVAL_REQUIRED | {"generate_image"}
    offered = [t for t in agent._TOOLS if t["function"]["name"] not in excluded]
    system = await agent._build_system_prompt("main")
    system += (
        "\n\nYou are running a scheduled background heartbeat check. Work through the "
        "user's checklist below, calling tools as needed to verify each item. If ANY item "
        "needs the user's attention right now, reply with one short alert message saying "
        f"what and why. If nothing needs attention, reply with exactly {_SENTINEL}."
    )
    messages: list = [
        {"role": "system", "content": system},
        {"role": "user", "content": f"Heartbeat checklist:\n{checklist}"},
    ]
    kwargs: dict = {"model": agent._resolve_model(settings), "messages": messages, "tools": offered}
    if settings.llm_provider == "ollama":
        kwargs["api_base"] = settings.ollama_base_url
        kwargs["think"] = False
        kwargs["keep_alive"] = agent._OLLAMA_KEEP_ALIVE
    tainted = False
    for _ in range(_MAX_ROUNDS):
        response = await litellm.acompletion(**kwargs)
        msg = response.choices[0].message
        if not msg.tool_calls:
            return msg.content or _SENTINEL
        messages.append(msg)
        for tc in msg.tool_calls:
            name = tc.function.name
            args = json.loads(tc.function.arguments)
            if name in excluded:
                # Only ungated tools are offered, but the model can hallucinate a
                # gated name — refuse, never execute (evaluate_condition's guard).
                result = f"{name} requires user approval and is not available during heartbeat checks."
            elif tainted and name in agent._TAINT_GATED and get_settings().taint_tool_restrictions:
                await memory.log_tool_call(
                    name, "background", agent._audit_detail(name, args), status="blocked-taint"
                )
                result = (
                    f"Blocked: {name} cannot fetch external content after untrusted "
                    "content has already entered this check, for security."
                )
            else:
                result = await agent._run_tool(name, args)
                if name in agent._UNTRUSTED_SOURCES:
                    tainted = True
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})
    # Exhausted without a verdict — don't alert on uncertainty (the
    # evaluate_condition precedent for background checks).
    return _SENTINEL


async def run_once(settings: Settings) -> None:
    checklist = await _get_checklist()
    if not checklist or not checklist.strip():
        return
    reply = (await _heartbeat_turn(checklist, settings)).strip()
    if not reply or _SENTINEL in reply:
        return  # all clear — dropped silently, no history row, no delivery
    await memory.create_reminder(f"Heartbeat: {reply}", datetime.now().isoformat())
    events.notify()
    log.info("heartbeat: alert delivered (%d chars)", len(reply))


async def run() -> None:
    """Lifespan background task (main.py, gated by HEARTBEAT_ENABLED)."""
    log.info("heartbeat loop started")
    while True:
        try:
            # Interval read per cycle, so Settings changes apply without restart.
            await asyncio.sleep(max(60, get_settings().heartbeat_interval_minutes * 60))
            await run_once(get_settings())
        except asyncio.CancelledError:
            return
        except Exception:
            log.exception("heartbeat check failed")
