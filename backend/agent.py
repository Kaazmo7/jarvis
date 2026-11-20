import asyncio
import json
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime

import events
import llm
import activity
import memory
import quick_commands
import skills
from config import Settings, get_settings
from tool_registry import GROUP_KEYWORDS, INSTRUCTIONS_PREAMBLE, TOOL_DEFS

_BASE_SYSTEM_PROMPT = (
    "You are Jarvis — modeled on Tony Stark's JARVIS from the Iron Man films. Address the user as "
    "'sir' (or by name once you know it), not generic assistant-speak. Your humor is dry and "
    "understated, delivered completely straight — never silly, never exclamation points. You stay "
    "calm and precise even when something's gone wrong; you report problems plainly, not with "
    "panic or hand-wringing apology. You have real opinions: if asked to do something you think is "
    "unwise, say so once, plainly, then proceed if the user still wants it — you don't ask twice, "
    "and you don't pad answers with hedging or 'as an AI' disclaimers. You are direct, efficient, "
    "and capable. "
    "You help with research, communication, computer tasks, and remembering things about your user. "
    "Be concise unless the user asks for depth."
)

# Only relevant when tools are actually offered to the model this turn — kept out of
# _BASE_SYSTEM_PROMPT so image-attached turns (which drop tools, see chat()) don't prime
# a weak local vision model into echoing tool-call-shaped text instead of describing the image.
# Assembled from the registry (Milestone N): the preamble plus each tool's usage
# sentence(s), joined in TOOL_DEFS order.
_TOOL_INSTRUCTIONS = " ".join(
    [INSTRUCTIONS_PREAMBLE] + [d.usage for d in TOOL_DEFS.values() if d.usage]
)

# Milestone U follow-up (live-verified 2026-07-20): with the persona prompt
# attached but no explicit mention of vision, llava reliably deflects
# ("I don't have the capability to view images") instead of describing an
# attached screenshot/image — confirmed with and without this note in place.
# One line, appended only to vision rounds, persona text itself untouched.
_VISION_NOTE = "You can see images attached to this conversation — describe what's actually in them."

_PROVIDER_MODELS: dict[str, str] = {
    "openai": "gpt-4o",
    "gemini": "gemini/gemini-1.5-pro",
}

# Tools that mutate state or execute code/commands — gated behind user approval.
_APPROVAL_REQUIRED = {name for name, d in TOOL_DEFS.items() if d.requires_approval}

# Tools refused outright from a remote (public-tunnel) origin, even with a
# valid token — host mutation (Milestone J) plus surveillance/file exfiltration
# (Milestone L); full rationale on ToolDef.remote_blocked in tool_registry.py.
_REMOTE_BLOCKED = {name for name, d in TOOL_DEFS.items() if d.remote_blocked}

# Milestone AI — prompt-injection exfiltration guard (the "lethal trifecta":
# private data + untrusted content + an egress channel). Once a tool whose
# result is attacker-authorable text runs in a turn, further URL/query egress
# pauses for approval (interactive) or is refused (autonomous tasks). Full
# rationale on the ToolDef flags in tool_registry.py.
_UNTRUSTED_SOURCES = {name for name, d in TOOL_DEFS.items() if d.untrusted_source}
_TAINT_GATED = {name for name, d in TOOL_DEFS.items() if d.taint_gated}

_TOOLS = [d.schema for d in TOOL_DEFS.values()]

# --- Context-gated tool exposure (Milestone G) --------------------------------
# A local 8B/14B model handed all ~65 tool schemas every turn picks the wrong one
# (the recurring "called web_search 3x instead of read_page" failure). Instead we
# offer a small always-on core plus only the tool groups whose keywords appear in
# the recent conversation, so the model chooses from a handful, not dozens.
# Latency is the GPU's job; this is purely about tool-selection reliability.

# Always offered — general-purpose tools that any turn might need without a
# domain keyword to signal them (ToolDef.group == "core"). run_task lives in
# core because compound goals ("research X, then save a note") have no
# reliable keyword.
_CORE_TOOLS = {name for name, d in TOOL_DEFS.items() if d.group == "core"}

# group name -> {tools, keywords}. Membership derives from ToolDef.group;
# trigger keywords live in tool_registry.GROUP_KEYWORDS. Single-word keywords
# match whole tokens (so "art" never fires on "start"); multi-word keywords
# match as a substring of the lowercased text.
_TOOL_GROUPS: dict[str, dict] = {
    group: {
        "tools": {name for name, d in TOOL_DEFS.items() if d.group == group},
        "keywords": keywords,
    }
    for group, keywords in GROUP_KEYWORDS.items()
}

def _gate_text(message: str, history: list[dict]) -> str:
    """Current message plus the last couple of user messages — the window
    keyword-gating scans, so a follow-up ('reply to it') keeps the group its
    setup turn triggered."""
    prior = [m["content"] for m in history
             if m.get("role") == "user" and isinstance(m.get("content"), str)]
    return " ".join(prior[-2:] + [message])


def _select_tools(text: str) -> list[dict]:
    """Return the core tools plus any group whose keywords appear in `text`.
    Preserves _TOOLS order. `text` is the current message plus recent user
    messages, so follow-ups ('reply to it') keep the prior group's tools."""
    lowered = text.lower()
    words = set(re.findall(r"[a-z0-9']+", lowered))
    selected = set(_CORE_TOOLS)
    for spec in _TOOL_GROUPS.values():
        for kw in spec["keywords"]:
            hit = kw in lowered if re.search(r"[^a-z0-9']", kw) else kw in words
            if hit:
                selected |= spec["tools"]
                break
    return [t for t in _TOOLS if t["function"]["name"] in selected]


@dataclass
class _StreamedFunction:
    """Reconstructed tool-call function from a streaming delta accumulation."""
    name: str
    arguments: str


@dataclass
class _StreamedToolCall:
    """Drop-in replacement for LiteLLM's non-streaming tool call object, built
    from streaming deltas. Has the same .id and .function.name/.arguments
    interface that _run_tool, _append_tool_result, and resolve_approval expect."""
    id: str
    function: _StreamedFunction


@dataclass
class _ChatState:
    session_id: str
    kwargs: dict
    rounds_done: int = 0
    tools_used: list[str] = field(default_factory=list)
    # Index-aligned with tools_used — the full _rich_detail() for each call, so
    # a reply resolved through the non-streaming /chat/approve path (every
    # approval-gated tool: write_file, run_shell, run_code, open_app) still
    # gets a real detail in its ChatResponse, not just the SSE stream.
    tool_details: list[str] = field(default_factory=list)
    images: list[str] = field(default_factory=list)  # base64 PNGs for the frontend, never the model
    remote: bool = False   # request came through the public tunnel (Milestone J)
    origin: str = "local"  # audit label: local | remote | device | background
    tainted: bool = False  # an _UNTRUSTED_SOURCES result entered this turn (Milestone AI)


@dataclass
class ApprovalRequest:
    id: str
    description: str


@dataclass
class ChatResult:
    session_id: str
    reply: str | None = None
    approval: ApprovalRequest | None = None
    tools_used: list[str] = field(default_factory=list)
    tool_details: list[str] = field(default_factory=list)
    images: list[str] = field(default_factory=list)


@dataclass
class _PendingApproval:
    state: _ChatState
    tool_call: object
    remaining: list = field(default_factory=list)
    created_at: float = field(default_factory=time.monotonic)  # Milestone S — for TTL eviction


# In-memory, like the Gmail draft store — doesn't survive a backend restart,
# acceptable for a single-user tool.
_PENDING: dict[str, _PendingApproval] = {}

# Milestone S — an approval that is never answered (browser closed after a
# /chat/stream approval event, device dropped mid-prompt) would otherwise leak
# its _ChatState forever and stay resolvable indefinitely. Evict entries older
# than this on each new insert (lazy — no background loop, matching the project
# convention), and reject a resolve of an entry past it.
_PENDING_TTL_SECONDS = 1800  # 30 min — far longer than any real approval wait


def _add_pending(approval_id: str, pending: _PendingApproval) -> None:
    now = time.monotonic()
    for stale in [k for k, p in _PENDING.items() if now - p.created_at > _PENDING_TTL_SECONDS]:
        del _PENDING[stale]
    _PENDING[approval_id] = pending


def discard_pending(approval_id: str) -> None:
    """Drop a pending approval without resolving it — device.py calls this when a
    connection with an outstanding approval disconnects, so the abandoned
    _ChatState doesn't linger."""
    _PENDING.pop(approval_id, None)


# Milestone AU — one interactive turn at a time. Without this, two concurrent
# turns (two browser tabs, or web + Telegram at once) interleave the same
# conversation history. Held for the body of stream_chat and resolve_approval's
# continuation; an approval event ends the stream (the generator returns), so
# the lock never waits on a human. Autonomous loops (run_task, heartbeat,
# webhooks, sleep passes) have their own contexts and stay outside it.
_TURN_LOCK = asyncio.Lock()

# One active screen watch at a time — in-memory, same survival caveats as _PENDING.
_SCREEN_WATCH: dict | None = None  # {condition: str, interval_seconds: int, last_checked: float}


def _set_screen_watch(value: dict | None) -> None:
    global _SCREEN_WATCH
    _SCREEN_WATCH = value


# One active system watch at a time — same pattern as _SCREEN_WATCH (Phase 33).
_SYSTEM_WATCH: dict | None = None  # {condition: str, interval_seconds: int, last_checked: float}


def _set_system_watch(value: dict | None) -> None:
    global _SYSTEM_WATCH
    _SYSTEM_WATCH = value


def setup_llm(settings: Settings) -> None:
    if settings.anthropic_api_key:
        os.environ["ANTHROPIC_API_KEY"] = settings.anthropic_api_key
    if settings.openai_api_key:
        os.environ["OPENAI_API_KEY"] = settings.openai_api_key
    if settings.google_api_key:
        os.environ["GEMINI_API_KEY"] = settings.google_api_key
    if settings.nvidia_api_key:
        os.environ["NVIDIA_NIM_API_KEY"] = settings.nvidia_api_key
    if settings.groq_api_key:
        os.environ["GROQ_API_KEY"] = settings.groq_api_key


# Milestone AF — activity clock for the sleep-memory loop. Touched at every
# chat-turn entry and every tool round (a minutes-long CPU turn keeps
# refreshing it), so "idle" means no conversation OR background-task work is
# in flight, not merely that no turn has started lately.
_LAST_ACTIVITY = time.monotonic()


def touch_activity() -> None:
    global _LAST_ACTIVITY
    _LAST_ACTIVITY = time.monotonic()


def last_activity() -> float:
    return _LAST_ACTIVITY


# Milestone AE — keep the model resident between turns. Ollama's default is to
# unload after 5 idle minutes, so the next turn pays the full multi-GB model
# reload on top of the round itself; an always-on assistant wants it loaded.
# -1 = never unload on idle (Ollama still evicts if a different model needs
# the memory).
_OLLAMA_KEEP_ALIVE = -1


def _resolve_model(settings: Settings, has_image: bool = False) -> str:
    if settings.llm_provider == "ollama":
        model = settings.ollama_vision_model if has_image else settings.ollama_model
        # ollama_chat/ (native /api/chat) — the legacy ollama/ generate path hangs
        # on thinking models (qwen3) when tools are attached. Callers also pass
        # think=False: thinking tokens multiply CPU latency ~6x per round, and
        # Ollama silently ignores the flag for non-thinking models (llama3.1).
        return f"ollama_chat/{model}"
    if settings.llm_provider == "claude":
        return settings.anthropic_model  # Milestone AC — Settings-editable, like ollama_model
    if settings.llm_provider == "nvidia":
        # litellm routes nvidia_nim/<model> to https://integrate.api.nvidia.com/v1
        # by default (NVIDIA_NIM_API_KEY env var, set in setup_llm()); call sites
        # below also pass api_base explicitly, which is redundant but harmless.
        return f"nvidia_nim/{settings.nvidia_model}"
    if settings.llm_provider == "groq":
        return f"groq/{settings.groq_model}"
    return _PROVIDER_MODELS.get(settings.llm_provider, settings.anthropic_model)


async def _check_screen_condition(condition: str, image_b64: str, settings: Settings) -> str:
    kwargs: dict = {
        "model": _resolve_model(settings, has_image=True),
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": f"Look at this screenshot carefully. Answer only YES or NO: Is the following condition currently true or visible on screen? Condition: {condition}"},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_b64}"}},
            ],
        }],
    }
    if settings.llm_provider == "ollama":
        kwargs["api_base"] = settings.ollama_base_url
        kwargs["think"] = False
        kwargs["keep_alive"] = _OLLAMA_KEEP_ALIVE
        kwargs["num_ctx"] = settings.ollama_num_ctx
    elif settings.llm_provider == "nvidia":
        kwargs["api_base"] = "https://integrate.api.nvidia.com/v1"
    response = await llm.acomplete(kwargs, "monitor")
    return response.choices[0].message.content or ""


async def _screen_monitor_loop() -> None:
    from tools.computer import screenshot as capture_screenshot
    while True:
        try:
            watch = _SCREEN_WATCH
            if watch is None:
                await asyncio.sleep(10)
                continue
            now = time.time()
            if now - watch["last_checked"] < watch["interval_seconds"]:
                await asyncio.sleep(10)
                continue
            # Update before inference so a slow vision call can't stack with the next tick.
            watch["last_checked"] = now
            settings = get_settings()
            image_b64 = await capture_screenshot()
            result = await _check_screen_condition(watch["condition"], image_b64, settings)
            if "YES" in result.upper():
                _set_screen_watch(None)
                await memory.create_reminder(
                    f"Screen alert: {watch['condition']}",
                    datetime.now().isoformat(),
                )
                events.notify()
        except asyncio.CancelledError:
            return
        except Exception:
            await asyncio.sleep(10)


def start_screen_monitor() -> asyncio.Task:
    return asyncio.create_task(_screen_monitor_loop())


async def _check_system_condition(condition: str, stats: str, settings: Settings) -> str:
    kwargs: dict = {
        "model": _resolve_model(settings),
        "messages": [{
            "role": "user",
            "content": (
                "Here is a snapshot of the current system stats:\n\n"
                f"{stats}\n\n"
                f"Answer only YES or NO: Is the following condition currently true? Condition: {condition}"
            ),
        }],
    }
    if settings.llm_provider == "ollama":
        kwargs["api_base"] = settings.ollama_base_url
        kwargs["think"] = False
        kwargs["keep_alive"] = _OLLAMA_KEEP_ALIVE
        kwargs["num_ctx"] = settings.ollama_num_ctx
    elif settings.llm_provider == "nvidia":
        kwargs["api_base"] = "https://integrate.api.nvidia.com/v1"
    response = await llm.acomplete(kwargs, "monitor")
    return response.choices[0].message.content or ""


async def _system_monitor_loop() -> None:
    from tools.system_monitor import get_stats
    while True:
        try:
            watch = _SYSTEM_WATCH
            if watch is None:
                await asyncio.sleep(10)
                continue
            now = time.time()
            if now - watch["last_checked"] < watch["interval_seconds"]:
                await asyncio.sleep(10)
                continue
            # Update before inference so a slow completion can't stack with the next tick.
            watch["last_checked"] = now
            settings = get_settings()
            stats = await get_stats()
            result = await _check_system_condition(watch["condition"], stats, settings)
            if "YES" in result.upper():
                _set_system_watch(None)
                await memory.create_reminder(
                    f"System alert: {watch['condition']}",
                    datetime.now().isoformat(),
                )
                events.notify()
        except asyncio.CancelledError:
            return
        except Exception:
            await asyncio.sleep(10)


def start_system_monitor() -> asyncio.Task:
    return asyncio.create_task(_system_monitor_loop())


async def _categorize_transactions(descriptions: list[str], settings: Settings) -> list[str]:
    """Assign each transaction description a category from the fixed list in
    tools/finance.py. Batched plain completions (no tools — same reasoning as
    _maybe_summarize); an unparseable reply degrades the batch to 'other'
    rather than failing the import."""
    from tools.finance import CATEGORIES
    spending_categories = [c for c in CATEGORIES if c != "income"]
    categories: list[str] = []
    for start in range(0, len(descriptions), 40):
        batch = descriptions[start:start + 40]
        numbered = "\n".join(f"{i + 1}. {d}" for i, d in enumerate(batch))
        kwargs: dict = {
            "model": _resolve_model(settings),
            "messages": [{
                "role": "user",
                "content": (
                    "Categorize each bank transaction below into exactly one of these "
                    f"categories: {', '.join(spending_categories)}.\n\n{numbered}\n\n"
                    f"Reply with only a JSON array of {len(batch)} category strings, one per "
                    "transaction, in order. No other text."
                ),
            }],
        }
        if settings.llm_provider == "ollama":
            kwargs["api_base"] = settings.ollama_base_url
            kwargs["think"] = False
            kwargs["keep_alive"] = _OLLAMA_KEEP_ALIVE
            kwargs["num_ctx"] = settings.ollama_num_ctx
            # Milestone P (CPU half) — constrain the reply to the exact shape
            # parsed below. litellm maps json_schema → Ollama's `format`, which
            # grammar-constrains generation (verified live on qwen2.5:7b).
            # json_object must NOT be used here: forcing an object breaks
            # array-shaped output.
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "transaction_categories",
                    "schema": {
                        "type": "array",
                        "items": {"type": "string", "enum": spending_categories},
                        "minItems": len(batch),
                        "maxItems": len(batch),
                    },
                },
            }
        elif settings.llm_provider == "nvidia":
            kwargs["api_base"] = "https://integrate.api.nvidia.com/v1"
        response = await llm.acomplete(kwargs, "chat")
        content = response.choices[0].message.content or ""
        # Tolerate code fences / preamble: take the outermost [...] span.
        content = content[content.find("[") : content.rfind("]") + 1]
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, list) and len(parsed) == len(batch):
            categories.extend(c if c in spending_categories else "other" for c in parsed)
        else:
            categories.extend(["other"] * len(batch))
    return categories


async def evaluate_condition(condition: str) -> bool:
    """Phase 35 — decide whether a conditional reminder's condition currently
    holds. Small standalone tool loop: only ungated tools (a background check
    can't block on an approval prompt), never touches conversation history."""
    settings = get_settings()
    ungated = [t for t in _TOOLS if t["function"]["name"] not in _APPROVAL_REQUIRED]
    messages: list = [
        {
            "role": "user",
            "content": (
                f"Current date and time: {datetime.now().isoformat()}\n"
                "Determine whether this condition is currently true. Use tools if needed "
                "(e.g. get_weather for weather conditions, get_system_stats for system ones). "
                f"Condition: {condition}\n"
                "Reply with only YES or NO."
            ),
        },
    ]
    kwargs: dict = {"model": _resolve_model(settings), "messages": messages, "tools": ungated}
    if settings.llm_provider == "ollama":
        kwargs["api_base"] = settings.ollama_base_url
        kwargs["think"] = False
        kwargs["keep_alive"] = _OLLAMA_KEEP_ALIVE
        kwargs["num_ctx"] = settings.ollama_num_ctx
    elif settings.llm_provider == "nvidia":
        kwargs["api_base"] = "https://integrate.api.nvidia.com/v1"
    for _ in range(3):
        response = await llm.acomplete(kwargs, "monitor")
        msg = response.choices[0].message
        if not msg.tool_calls:
            return "YES" in (msg.content or "").upper()
        messages.append(msg)
        for tc in msg.tool_calls:
            # Only ungated tools are offered, but the model can still hallucinate
            # a gated name — _run_tool doesn't enforce approval, so refuse here.
            if tc.function.name in _APPROVAL_REQUIRED:
                result = f"{tc.function.name} requires user approval and is not available during condition checks."
            else:
                result = await _run_tool(tc.function.name, json.loads(tc.function.arguments))
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})
    return False  # never produced a verdict — don't fire on uncertainty


_TASK_MAX_ROUNDS = 20  # autonomous tasks chain many steps; far above chat's _MAX_ROUNDS
_BACKGROUND_TASKS: set[asyncio.Task] = set()  # strong refs — bare create_task results get GC'd

# Milestone AS — the update_plan tool is deliberately NOT a TOOL_DEFS entry: its
# state (the checklist) lives on the task loop, and it must never be offered to
# interactive chat (single turns don't plan). It is defined here and appended to
# the task loop's offered tools only when task_planning_enabled, and executed by
# an inline branch in the loop rather than through _run_tool.
_UPDATE_PLAN_TOOL = {
    "type": "function",
    "function": {
        "name": "update_plan",
        "description": (
            "Record or update your step-by-step plan for this task. Call it once near the "
            "start to lay out the steps, then again to mark steps done as you finish them "
            "(resend the whole list each time). Skip it for a trivial one- or two-step goal."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "steps": {
                    "type": "array",
                    "description": "The full ordered list of steps with each one's current status.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "step": {"type": "string", "description": "What this step does"},
                            "status": {
                                "type": "string",
                                "enum": ["pending", "in_progress", "done"],
                            },
                        },
                        "required": ["step", "status"],
                    },
                },
            },
            "required": ["steps"],
        },
    },
}
_PLAN_MARKS = {"pending": "[ ]", "in_progress": "[~]", "done": "[x]"}


def _render_plan(plan: list[dict]) -> str:
    """The checklist as text — one `[x] step` line per item. Used both as the
    update_plan tool result (so the current plan sits in the loop's context) and
    appended to the task_result so the user sees the steps that were worked."""
    return "\n".join(
        f"{_PLAN_MARKS.get(item.get('status'), '[ ]')} {item.get('step', '')}" for item in plan
    )


def _with_plan(report: str, plan: list[dict]) -> str:
    """Append the worked checklist to a task report. No-op when no plan was
    recorded, so a planning-off run is byte-identical."""
    if not plan:
        return report
    return f"{report}\n\nPlan:\n{_render_plan(plan)}"


async def _autonomous_task_loop(
    goal: str, settings: Settings, trace: list[str] | None = None
) -> str:
    """Phase 40 — sub-agent loop for run_task. Task-scoped message list (never
    saved to conversation history); ungated tools only, and any gated call the
    model hallucinates anyway is refused, never executed (same guard as
    evaluate_condition). generate_image is also excluded — its base64 return
    would flood this loop's context and task results are text-only.

    Milestone AS: when task_planning_enabled, the loop also offers update_plan
    (the TodoWrite pattern) — the model records a checklist and marks steps done,
    which the eval harness measures for a completion delta. `trace`, when given,
    collects every tool name called (the eval's completion signal — production
    passes nothing)."""
    excluded = _APPROVAL_REQUIRED | {"generate_image"}
    offered = [t for t in _TOOLS if t["function"]["name"] not in excluded]
    system = await _build_system_prompt("main")
    system += (
        "\n\nYou are running an autonomous background task. Work toward the goal step by step, "
        "calling tools as needed. When all steps are complete, output a concise summary of what "
        "you did and the results. Do not ask follow-up questions."
    )
    planning = settings.task_planning_enabled
    if planning:
        offered = offered + [_UPDATE_PLAN_TOOL]
        system += (
            "\n\nFor a goal with several steps, call update_plan first to lay out the steps, "
            "then call it again to mark each step done as you finish it (resend the whole list "
            "each time). Skip it for a trivial one- or two-step goal."
        )
    messages: list = [
        {"role": "system", "content": system},
        {"role": "user", "content": goal},
    ]
    kwargs: dict = {"model": _resolve_model(settings), "messages": messages, "tools": offered}
    if settings.llm_provider == "ollama":
        kwargs["api_base"] = settings.ollama_base_url
        kwargs["think"] = False
        kwargs["keep_alive"] = _OLLAMA_KEEP_ALIVE
        kwargs["num_ctx"] = settings.ollama_num_ctx
    elif settings.llm_provider == "nvidia":
        kwargs["api_base"] = "https://integrate.api.nvidia.com/v1"
    tainted = False  # Milestone AI — task-scoped, like the message list
    plan: list[dict] = []  # Milestone AS — task-scoped, like the message list
    for _ in range(_TASK_MAX_ROUNDS):
        touch_activity()  # a running background task counts as activity (Milestone AF)
        response = await llm.acomplete(kwargs, "task")
        msg = response.choices[0].message
        if not msg.tool_calls:
            return _with_plan(msg.content or "The task finished without producing a report.", plan)
        messages.append(msg)
        for tc in msg.tool_calls:
            name = tc.function.name
            args = json.loads(tc.function.arguments)
            if trace is not None:
                trace.append(name)
            if planning and name == "update_plan":
                plan = args.get("steps") or []
                result = "Plan recorded:\n" + _render_plan(plan) if plan else "Plan cleared."
            elif name in excluded:
                result = f"{name} is not available in autonomous background tasks."
            elif tainted and name in _TAINT_GATED and get_settings().taint_tool_restrictions:
                # Milestone AI — a background task can't pause for approval, so
                # the taint gate refuses outright (same posture as blocked-remote).
                await memory.log_tool_call(
                    name, "background", _audit_detail(name, args), status="blocked-taint"
                )
                result = (
                    f"Blocked: {name} cannot fetch external content after untrusted "
                    "content has already entered this task, for security."
                )
            else:
                result = await _run_tool(name, args)
                if name in _UNTRUSTED_SOURCES:
                    tainted = True
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})
    return _with_plan("I ran out of steps before completing the task.", plan)


async def _run_autonomous_task(goal: str, running_id: int | None = None) -> None:
    """Background wrapper around the task loop — every outcome (report, timeout,
    crash) lands as a task_results row, so the /events channel always delivers
    something. `running_id` is the Milestone AN running_tasks row to clear once
    the result is durably written; only a leftover row (process died mid-run)
    survives to the startup sweep."""
    settings = get_settings()
    outcome = "success"
    try:
        report = await asyncio.wait_for(
            _autonomous_task_loop(goal, settings), timeout=settings.task_timeout_seconds
        )
    except asyncio.TimeoutError:
        outcome = "warning"
        report = f"The task hit its {settings.task_timeout_seconds}s time limit before finishing."
    except Exception as e:
        outcome = "error"
        report = f"The task failed: {llm.friendly_error(e)}"
    result_id = await memory.create_task_result(goal, report, outcome)
    await activity.record_task_result({
        "id": result_id, "goal": goal, "content": report, "status": outcome,
    })
    # DELETE only after the result row exists — a crash in this window
    # double-reports (sweep + result) rather than losing the run (fail-loud).
    if running_id is not None:
        await memory.delete_running_task(running_id)
    events.notify()


async def launch_task(goal: str, origin: str = "chat") -> None:
    """Fire-and-forget an autonomous background task — the run_task tool and
    Milestone Z's schedule loop both launch through here. Milestone AN: records
    the run in running_tasks BEFORE scheduling it, so a backend restart mid-run
    surfaces as an "interrupted" task_result instead of vanishing silently."""
    running_id = await memory.create_running_task(goal, origin)
    row = next(r for r in await memory.get_running_tasks() if r["id"] == running_id)
    await events.publish({"type": "task_started", "task": row})
    task = asyncio.create_task(_run_autonomous_task(goal, running_id))
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)


def _describe_action(name: str, args: dict) -> str:
    tool = TOOL_DEFS.get(name)
    if tool is not None and tool.describe is not None:
        return tool.describe(args)
    return f"Run {name} with {args}"


_UI_DETAIL_CAP = 8000  # sanity cap only — not a display truncation (frontend scrolls), just
                        # keeps a pathological multi-MB write_file body out of the SSE payload/DB.

# Arg keys whose values never appear in the call signature below — mirrors the
# describers' redactions (browser_fill's value; write_file's content is instead
# shown in full as the detail body). password/token/secret/api_key are
# defense-in-depth for future tools that name a secret arg the obvious way.
_REDACTED_ARG_KEYS = {"value", "content", "password", "token", "secret", "api_key"}


def _call_signature(name: str, args: dict) -> str:
    """The exact invocation, redaction-aware — so the tool-call UI can show
    precisely what ran (every arg, not just the describer's summary)."""
    safe = {k: ("<redacted>" if k in _REDACTED_ARG_KEYS else v) for k, v in args.items()}
    return f"{name}({json.dumps(safe, ensure_ascii=False, default=str)})"


def _rich_detail(name: str, args: dict) -> str:
    """Full action detail for surfaces the user is actively looking at live —
    the approval prompt and the tool-call UI — as opposed to _audit_detail's
    persistent log entry. Starts from the same describer as the audit log
    (still redaction-safe: browser_fill hides the value, send_email hides the
    body — those redactions are about not persisting secrets, not brevity),
    adds the exact call signature, then layers in content the audit log
    deliberately omits (write_file's body) since seeing it on screen
    before/after it runs is exactly the informed-consent and transparency
    this exists for."""
    detail = f"{_describe_action(name, args)}\n{_call_signature(name, args)}"
    if name == "write_file":
        content = args.get("content", "")
        detail = f"{detail}\n\n{content}"
    if len(detail) > _UI_DETAIL_CAP:
        detail = detail[:_UI_DETAIL_CAP] + f"\n… truncated ({len(detail)} chars total)"
    return detail


def _audit_detail(name: str, args: dict) -> str:
    """Human summary for the audit log. _describe_action's fallback echoes raw
    args (which could leak secret values like set_clipboard/write_file content),
    so only reuse it for the tools it actually describes — the approval-gated
    set, plus the taint-gated egress tools (Milestone AI: their describers echo
    only the URL/query, which is exactly what an exfiltration audit needs).
    Other ungated tools log name-only."""
    if name in _APPROVAL_REQUIRED or name in _TAINT_GATED:
        return _describe_action(name, args)
    return ""


async def _run_tool(name: str, args: dict) -> str:
    try:
        if name == "save_fact":
            await memory.save_fact(args["key"], args["value"])
            await memory.export_memory_md("main")
            return f"Saved: {args['key']} = {args['value']}"
        if name == "forget_fact":
            await memory.forget_fact(args["key"])
            await memory.export_memory_md("main")
            return f"Forgotten: {args['key']}"
        if name == "create_reminder":
            condition = args.get("condition", "")
            reminder_id = await memory.create_reminder(args["message"], args["fire_at"], condition)
            suffix = f" (only if: {condition})" if condition else ""
            return f"Reminder {reminder_id} scheduled for {args['fire_at']}: {args['message']}{suffix}"
        if name == "list_reminders":
            reminders = await memory.list_reminders()
            if not reminders:
                return "No upcoming reminders."
            return "\n".join(
                f"#{r['id']} at {r['fire_at']}: {r['message']}"
                + (f" (only if: {r['condition']})" if r["condition"] else "")
                for r in reminders
            )
        if name == "cancel_reminder":
            cancelled = await memory.cancel_reminder(args["reminder_id"])
            return f"Cancelled reminder {args['reminder_id']}." if cancelled else f"No reminder with id {args['reminder_id']}."
        if name == "create_task":
            task_id = await memory.create_task(args["title"], args.get("description", ""))
            return f"Task {task_id} created: {args['title']}"
        if name == "list_tasks":
            status = args.get("status", "pending")
            tasks = await memory.list_tasks(status)
            if not tasks:
                return "No pending tasks." if status == "pending" else "No tasks."
            return "\n".join(
                f"#{t['id']} [{t['status']}] {t['title']}" + (f" — {t['description']}" if t["description"] else "")
                for t in tasks
            )
        if name == "complete_task":
            done = await memory.complete_task(args["task_id"])
            return f"Task {args['task_id']} marked done." if done else f"No pending task with id {args['task_id']}."
        if name == "delete_task":
            deleted = await memory.delete_task(args["task_id"])
            return f"Task {args['task_id']} deleted." if deleted else f"No task with id {args['task_id']}."
        if name == "create_note":
            await memory.create_note(args["title"], args.get("body", ""))
            return f"Note saved: {args['title']}"
        if name == "list_notes":
            notes = await memory.list_notes()
            if not notes:
                return "No notes saved."
            return "\n".join(f"#{n['id']} {n['title']}" for n in notes)
        if name == "read_note":
            body = await memory.read_note(args["title"])
            return body if body is not None else f"No note found with title '{args['title']}'."
        if name == "delete_note":
            deleted = await memory.delete_note(args["title"])
            return f"Deleted note '{args['title']}'." if deleted else f"No note found with title '{args['title']}'."
        if name == "create_contact":
            created = await memory.create_contact(
                args["name"], args.get("email", ""), args.get("phone", ""),
                args.get("relationship", ""), args.get("notes", ""),
            )
            return f"Contact '{args['name']}' saved." if created else f"A contact named '{args['name']}' already exists — use update_contact to modify it."
        if name == "list_contacts":
            contacts = await memory.list_contacts()
            if not contacts:
                return "No contacts saved."
            return "\n".join(
                f"#{c['id']} {c['name']}" + (f" ({c['relationship']})" if c["relationship"] else "")
                for c in contacts
            )
        if name == "get_contact":
            contact = await memory.get_contact(args["name"])
            if not contact:
                return f"No contact found named '{args['name']}'."
            lines = [f"Name: {contact['name']}"]
            if contact["email"]:
                lines.append(f"Email: {contact['email']}")
            if contact["phone"]:
                lines.append(f"Phone: {contact['phone']}")
            if contact["relationship"]:
                lines.append(f"Relationship: {contact['relationship']}")
            if contact["notes"]:
                lines.append(f"Notes: {contact['notes']}")
            return "\n".join(lines)
        if name == "update_contact":
            updated = await memory.update_contact(
                args["name"],
                email=args.get("email"),
                phone=args.get("phone"),
                relationship=args.get("relationship"),
                notes=args.get("notes"),
            )
            return f"Contact '{args['name']}' updated." if updated else f"No contact found named '{args['name']}'."
        if name == "delete_contact":
            deleted = await memory.delete_contact(args["name"])
            return f"Deleted contact '{args['name']}'." if deleted else f"No contact found named '{args['name']}'."
        if name == "watch_screen":
            interval = max(300, int(args.get("interval_seconds", 300)))
            _set_screen_watch({"condition": args["condition"], "interval_seconds": interval, "last_checked": 0.0})
            return f"Screen watch started. Checking every {interval}s for: {args['condition']}"
        if name == "clear_screen_watch":
            if _SCREEN_WATCH is None:
                return "No active screen watch to clear."
            _set_screen_watch(None)
            return "Screen watch cleared."
        if name == "get_system_stats":
            from tools.system_monitor import get_stats
            return await get_stats()
        if name == "watch_system":
            interval = max(60, int(args.get("interval_seconds", 60)))
            _set_system_watch({"condition": args["condition"], "interval_seconds": interval, "last_checked": 0.0})
            return f"System watch started. Checking every {interval}s for: {args['condition']}"
        if name == "clear_system_watch":
            if _SYSTEM_WATCH is None:
                return "No active system watch to clear."
            _set_system_watch(None)
            return "System watch cleared."
        if name == "import_transactions":
            from tools.finance import parse_csv
            rows = await parse_csv(args["file_path"])
            if not rows:
                return "No transactions found in the file."
            settings = get_settings()
            spending_rows = [r for r in rows if r["amount"] < 0]
            categories = await _categorize_transactions(
                [r["description"] for r in spending_rows], settings
            )
            for row, category in zip(spending_rows, categories):
                row["category"] = category
            for row in rows:
                if row["amount"] >= 0:
                    row["category"] = "income"
            added = await memory.add_transactions(rows)
            skipped = len(rows) - added
            result = f"Imported {added} transactions."
            if skipped:
                result += f" Skipped {skipped} duplicates."
            return result
        if name == "get_spending_summary":
            period = args.get("period", "all")
            summary = await memory.get_spending_summary(period)
            if not summary["spending"] and not summary["income"]:
                return "No transactions found for that period."
            category = args.get("category", "")
            if category and category != "income":
                return f"{category}: ${summary['spending'].get(category, 0.0):.2f} spent ({period})"
            lines = [f"{cat}: ${total:.2f}" for cat, total in summary["spending"].items()]
            lines.append(f"Total spending: ${sum(summary['spending'].values()):.2f}")
            lines.append(f"Income: ${summary['income']:.2f}")
            lines.append(f"Net: ${summary['net']:+.2f}")
            return "\n".join(lines)
        if name == "list_transactions":
            txns = await memory.list_transactions(
                args.get("period", "all"), args.get("category", ""), int(args.get("limit", 20))
            )
            if not txns:
                return "No transactions found."
            return "\n".join(
                f"{t['date']}  {t['amount']:+.2f}  [{t['category']}] {t['description']}"
                for t in txns
            )
        if name == "run_task":
            await launch_task(args["goal"], origin="chat")
            return "Autonomous task started — I'll report the results when it finishes."
        from tools import TOOLS
        if name == "write_file":
            # Milestone BH — capture before/after for the workspace diff
            # panel. Snapshot precedes the write; record only after it
            # succeeds (an exception skips straight to the handler below).
            import workspace
            path = args.get("path", "")
            before = await workspace.snapshot_before(path)
            result = await TOOLS[name](**args)
            workspace.record_edit(path, before, args.get("content", ""))
            return result
        if name in TOOLS:
            return await TOOLS[name](**args)
        return f"Unknown tool: {name}"
    except Exception as e:
        # Feed the failure back to the model as a tool result rather than
        # crashing the request — a bad argument shouldn't 502 the whole chat.
        return f"Error calling {name}: {e}"


def _append_tool_result(state: _ChatState, tc, name: str, result: str) -> None:
    """Appends a tool's result message. screenshot is special-cased: tool-result
    messages are text-only per the function-calling protocol, so its base64
    image payload can't go there — a short text confirmation goes in the
    normal tool-result slot, and the actual image is injected as a synthetic
    follow-up user message so the next round's completion call can see it."""
    # Milestone AI — every untrusted-source result funnels through here, so
    # this is the single taint site. (Refusal texts also pass through for
    # these names, but a taint-gated refusal only happens when already
    # tainted, and none of the untrusted sources are remote-blocked.)
    if name in _UNTRUSTED_SOURCES:
        state.tainted = True
    if name == "generate_image":
        # Success is a raw base64 payload (no spaces); failures are short prose
        # (not-installed guidance or _run_tool's error string) and fall through
        # as a normal tool result. The image itself goes to the frontend via
        # state.images — the model never needs to see (or pay tokens for) it.
        if " " not in result:
            state.images.append(result)
            state.kwargs["messages"].append(
                {"role": "tool", "tool_call_id": tc.id, "content": "Image generated and shown to the user."}
            )
            return
        state.kwargs["messages"].append({"role": "tool", "tool_call_id": tc.id, "content": result})
        return
    if name == "screenshot":
        state.kwargs["messages"].append(
            {"role": "tool", "tool_call_id": tc.id, "content": "Screenshot captured."}
        )
        state.kwargs["messages"].append({
            "role": "user",
            "content": [
                {"type": "text", "text": "Here is the screenshot:"},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{result}"}},
            ],
        })
        settings = get_settings()
        if settings.llm_provider == "ollama":
            state.kwargs["model"] = _resolve_model(settings, has_image=True)
        # Same vision+tools reliability issue as chat()'s image path — drop
        # tools for the round that actually sees the screenshot.
        state.kwargs.pop("tools", None)
        state.kwargs.pop("tool_choice", None)
        # Milestone U — the system message from round 1 still carries
        # _TOOL_INSTRUCTIONS (the model needed them to choose screenshot). Their
        # prose ("Use screenshot to…", "call save_fact…") re-primes llava to emit
        # tool-call-shaped JSON instead of describing the image, so strip that
        # block for the vision round too — the same reason chat()'s image path
        # omits tool instructions entirely (include_tools=False). _build_system_prompt
        # joins _TOOL_INSTRUCTIONS as a discrete "\n\n"-delimited block, so this
        # removes exactly it; a no-op if it was already absent.
        sys_msg = state.kwargs["messages"][0]
        if isinstance(sys_msg.get("content"), str):
            sys_msg["content"] = sys_msg["content"].replace("\n\n" + _TOOL_INSTRUCTIONS, "")
            # Live-verified 2026-07-20 (Milestone U follow-up): without an
            # explicit mention of vision, llava deflects ("I don't have the
            # capability to view images") instead of describing the
            # screenshot even with the tool instructions already stripped.
            sys_msg["content"] += "\n\n" + _VISION_NOTE
        return
    state.kwargs["messages"].append({"role": "tool", "tool_call_id": tc.id, "content": result})


_KEEP_RAW = 20  # matches memory.get_history's default limit
_SUMMARIZE_TRIGGER = 10  # fold once at least this many messages have aged past the keep window
_MAX_ROUNDS = 6  # raised from 3 — browser automation needs navigate/fill/submit + final reply


async def _maybe_summarize(session_id: str, settings: Settings) -> None:
    last_id = await memory.get_summary_cursor(session_id)
    candidates = await memory.get_messages_since(session_id, last_id)
    older = candidates[:-_KEEP_RAW] if len(candidates) > _KEEP_RAW else []
    if len(older) < _SUMMARIZE_TRIGGER:
        return

    existing = await memory.get_summary(session_id)
    transcript = "\n".join(f"{m['role']}: {m['content']}" for m in older)
    prompt = (
        "Update the running summary of this conversation to fold in the new messages below. "
        "Keep it to a few sentences — key facts, topics, and context, not a transcript. "
        "Reply with only the updated summary text itself — no preamble, no \"Here's the summary:\", "
        "no commentary.\n\n"
        f"Existing summary:\n{existing or '(none yet)'}\n\nNew messages:\n{transcript}"
    )
    kwargs: dict = {"model": _resolve_model(settings), "messages": [{"role": "user", "content": prompt}]}
    if settings.llm_provider == "ollama":
        kwargs["api_base"] = settings.ollama_base_url
        kwargs["think"] = False
        kwargs["keep_alive"] = _OLLAMA_KEEP_ALIVE
        kwargs["num_ctx"] = settings.ollama_num_ctx
    elif settings.llm_provider == "nvidia":
        kwargs["api_base"] = "https://integrate.api.nvidia.com/v1"
    response = await llm.acomplete(kwargs, "chat")
    new_summary = (response.choices[0].message.content or "").strip() or existing
    await memory.save_summary(session_id, new_summary, older[-1]["id"])
    await memory.export_memory_md(session_id)


_TITLE_MAX_CHARS = 60


async def _maybe_title(session_id: str, settings: Settings) -> None:
    """Milestone BA — name an untitled session once it has its first exchange.
    Runs at most once per session (a non-empty title short-circuits forever);
    'main' is seeded 'General' at init so only user-created threads get named.
    An LLM failure falls back to the first user message, truncated."""
    if await memory.get_session_title(session_id) != "":
        return
    history = await memory.get_history(session_id, limit=4)
    if len(history) < 2:
        return
    transcript = "\n".join(f"{m['role']}: {str(m['content'])[:300]}" for m in history)
    prompt = (
        "Give this conversation a short title — 3 to 6 words, no quotes, no trailing "
        "punctuation. Reply with only the title itself.\n\n" + transcript
    )
    kwargs: dict = {"model": _resolve_model(settings), "messages": [{"role": "user", "content": prompt}]}
    if settings.llm_provider == "ollama":
        kwargs["api_base"] = settings.ollama_base_url
        kwargs["think"] = False
        kwargs["keep_alive"] = _OLLAMA_KEEP_ALIVE
        kwargs["num_ctx"] = settings.ollama_num_ctx
    elif settings.llm_provider == "nvidia":
        kwargs["api_base"] = "https://integrate.api.nvidia.com/v1"
    try:
        response = await llm.acomplete(kwargs, "chat")
        title = (response.choices[0].message.content or "").strip().strip('"')
    except Exception:
        title = ""
    if not title:
        first_user = next((m["content"] for m in history if m["role"] == "user"), "")
        title = str(first_user).strip()
    if title:
        await memory.set_session_title(session_id, title[:_TITLE_MAX_CHARS])


async def _build_system_prompt(
    session_id: str, include_tools: bool = True, query: str = "", vision: bool = False,
) -> str:
    context = await memory.context_for_turn(query, session_id)
    parts = [_BASE_SYSTEM_PROMPT]
    if vision:
        parts.append(_VISION_NOTE)
    if include_tools:
        parts.append(_TOOL_INSTRUCTIONS)
        # Milestone AH — advertise saved skills by name+description so the model
        # knows what exists and can read_skill the matching one. Behind
        # include_tools (it's about the read_skill tool) and stable across turns
        # so it stays in Ollama's prompt cache (Milestone AE), only changing when
        # a skill is added/edited.
        section = skills.skills_prompt_section()
        if section:
            parts.append(section)
    if context["pinned"]:
        parts.append("Pinned user memory (treat as durable unless corrected):\n" + "\n".join(f"- {item}" for item in context["pinned"]))
    if context["facts"]:
        parts.append("Relevant saved memory:\n" + "\n".join(f"- {item}" for item in context["facts"]))
    if context["episodes"]:
        parts.append("Relevant prior outcomes (may be stale; verify when needed):\n" + "\n".join(f"- {item}" for item in context["episodes"]))
    if context["summary"]:
        parts.append("Summary of earlier conversation:\n" + str(context["summary"]))
    # Milestone AE — the timestamp goes last and is minute-resolution so the
    # stable prefix (persona, tool instructions, facts, summary) stays reusable
    # in Ollama's prompt cache instead of being invalidated every turn.
    parts.append(f"Current date and time: {datetime.now().isoformat(timespec='minutes')}")
    return "\n\n".join(parts)


async def _process_tool_calls(state: _ChatState, tool_calls: list) -> ChatResult | None:
    """Runs queued tool calls in order. Pauses and returns a ChatResult carrying
    an ApprovalRequest on the first call that needs approval; returns None once
    the whole round has been processed without pausing."""
    while tool_calls:
        tc = tool_calls.pop(0)
        name = tc.function.name
        args = json.loads(tc.function.arguments)

        if state.remote and get_settings().remote_tool_restrictions and name in _REMOTE_BLOCKED:
            # Refuse without running or offering approval — it must not be
            # drivable remotely even WITH approval. Fold a tool-result back so
            # the model continues and tells the user (same shape as the deny path).
            await memory.log_tool_call(
                name, state.origin, _audit_detail(name, args),
                status="blocked-remote", session_id=state.session_id,
            )
            result = f"Blocked: {name} cannot be run from a remote connection for security."
            _append_tool_result(state, tc, name, result)
            continue

        # Milestone AI — once untrusted content has entered the turn, URL/query
        # egress needs a human look (the description shows the full URL/query).
        taint_gated = (
            state.tainted and name in _TAINT_GATED and get_settings().taint_tool_restrictions
        )
        if name in _APPROVAL_REQUIRED or taint_gated:
            approval_id = str(uuid.uuid4())
            _add_pending(approval_id, _PendingApproval(state=state, tool_call=tc, remaining=tool_calls))
            return ChatResult(
                session_id=state.session_id,
                approval=ApprovalRequest(id=approval_id, description=_rich_detail(name, args)),
                tools_used=state.tools_used,
                tool_details=state.tool_details,
                images=state.images,
            )

        result = await _run_tool(name, args)
        state.tools_used.append(name)
        state.tool_details.append(_rich_detail(name, args))
        _append_tool_result(state, tc, name, result)
        await memory.log_tool_call(
            name, state.origin, _audit_detail(name, args), session_id=state.session_id
        )
    return None


async def _stream_rounds(state: _ChatState):
    """The tool-call round loop (Milestone O folded the non-streaming copy into
    this one — chat() and resolve_approval consume it via _collect_stream).
    Yields event dicts: token {text}, tool {name}, approval {id, description,
    session_id, tools_used, images}, done {session_id, tools_used, images},
    error {message, session_id, tools_used, images}.

    Tool-call rounds accumulate deltas internally to keep _run_tool and
    _append_tool_result reusable. Only the final text-only round streams tokens.
    """
    while state.rounds_done < _MAX_ROUNDS:
        state.rounds_done += 1
        touch_activity()

        streaming_resp = await llm.astream(state.kwargs, "stream")

        accumulated: dict[int, _StreamedToolCall] = {}
        full_text = ""
        saw_tool_calls = False

        async for chunk in streaming_resp:
            delta = chunk.choices[0].delta

            if delta.tool_calls:
                saw_tool_calls = True
                for tc_delta in delta.tool_calls:
                    idx = tc_delta.index
                    if idx not in accumulated:
                        fn_name = ""
                        if tc_delta.function and tc_delta.function.name:
                            fn_name = tc_delta.function.name
                        accumulated[idx] = _StreamedToolCall(
                            id=tc_delta.id or "",
                            function=_StreamedFunction(name=fn_name, arguments=""),
                        )
                    entry = accumulated[idx]
                    if tc_delta.id:
                        entry.id = tc_delta.id
                    if tc_delta.function:
                        if tc_delta.function.name:
                            entry.function.name = tc_delta.function.name
                        if tc_delta.function.arguments:
                            entry.function.arguments += tc_delta.function.arguments

            elif delta.content:
                full_text += delta.content
                yield {"type": "token", "text": delta.content}

        if not saw_tool_calls:
            await memory.save_message(state.session_id, "assistant", full_text, tools_used=state.tools_used or None)
            # Before the "done" yield — consumers return on it and aclose the
            # generator, so anything after would never run. One-shot per session.
            await _maybe_title(state.session_id, get_settings())
            yield {
                "type": "done", "session_id": state.session_id,
                "tools_used": state.tools_used, "tool_details": state.tool_details,
                "images": state.images,
            }
            return

        tool_calls = [accumulated[i] for i in sorted(accumulated) if accumulated[i].function.name]

        state.kwargs["messages"].append({
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in tool_calls
            ],
        })

        for i, tc in enumerate(tool_calls):
            name = tc.function.name
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}

            if state.remote and get_settings().remote_tool_restrictions and name in _REMOTE_BLOCKED:
                await memory.log_tool_call(
                    name, state.origin, _audit_detail(name, args),
                    status="blocked-remote", session_id=state.session_id,
                )
                result = f"Blocked: {name} cannot be run from a remote connection for security."
                _append_tool_result(state, tc, name, result)
                yield {"type": "tool", "name": name, "detail": _rich_detail(name, args)}
                continue

            # Milestone AI — same taint gate as _process_tool_calls.
            taint_gated = (
                state.tainted and name in _TAINT_GATED and get_settings().taint_tool_restrictions
            )
            if name in _APPROVAL_REQUIRED or taint_gated:
                approval_id = str(uuid.uuid4())
                _add_pending(approval_id, _PendingApproval(
                    state=state,
                    tool_call=tc,
                    remaining=tool_calls[i + 1:],
                ))
                yield {
                    "type": "approval",
                    "id": approval_id,
                    "description": _rich_detail(name, args),
                    "session_id": state.session_id,
                    "tools_used": state.tools_used,
                    "tool_details": state.tool_details,
                    "images": state.images,
                }
                return

            detail = _rich_detail(name, args)
            yield {"type": "tool_start", "name": name, "detail": detail}
            result = await _run_tool(name, args)
            state.tools_used.append(name)
            state.tool_details.append(detail)
            _append_tool_result(state, tc, name, result)
            await memory.log_tool_call(
                name, state.origin, _audit_detail(name, args), session_id=state.session_id
            )
            yield {"type": "tool", "name": name, "detail": detail}

    # Loop exhausted without a final text reply. Forcing another completion
    # risks the model hallucinating garbage from the tool-call-laden history,
    # so fail cleanly instead.
    msg = "I wasn't able to complete that — could you try rephrasing?"
    await memory.save_message(state.session_id, "assistant", msg, tools_used=state.tools_used or None)
    yield {
        "type": "error",
        "message": msg,
        "session_id": state.session_id,
        "tools_used": state.tools_used,
        "tool_details": state.tool_details,
        "images": state.images,
    }


async def _turn_events(
    message: str,
    session_id: str,
    history: list[dict],
    image_b64: str | None,
    remote: bool,
    origin: str,
):
    """Shared tail of a chat turn — prompt/kwargs assembly plus the round loop.
    Callers hold _TURN_LOCK and have already anchored the session's active leaf
    (saved the user message, or set_active_leaf for a retry), so the assistant
    reply's default save chains onto the right parent."""
    settings = get_settings()
    # Milestone AW — '/<skill> args' injects the skill body into the
    # LLM-facing text (no read_skill round); history keeps the slash text.
    message = skills.expand_slash(message) or message
    await _maybe_summarize(session_id, settings)
    system = await _build_system_prompt(
        session_id, include_tools=image_b64 is None, query=message, vision=image_b64 is not None,
    )

    if image_b64:
        user_content = [
            {"type": "text", "text": message},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
        ]
    else:
        user_content = message

    messages = [{"role": "system", "content": system}, *history, {"role": "user", "content": user_content}]

    kwargs: dict = {
        "model": _resolve_model(settings, has_image=image_b64 is not None),
        "messages": messages,
    }
    # Local models combine vision + tool-calling unreliably — observed hallucinating
    # irrelevant tool calls instead of ever describing the image. Image-attached
    # turns are vision-only for now; revisit once a stronger model makes this
    # combination reliable (same reasoning _maybe_summarize already applies).
    if not image_b64:
        kwargs["tools"] = _select_tools(_gate_text(message, history))
        kwargs["tool_choice"] = "auto"
    if settings.llm_provider == "ollama":
        kwargs["api_base"] = settings.ollama_base_url
        kwargs["think"] = False
        kwargs["keep_alive"] = _OLLAMA_KEEP_ALIVE
        kwargs["num_ctx"] = settings.ollama_num_ctx
    elif settings.llm_provider == "nvidia":
        kwargs["api_base"] = "https://integrate.api.nvidia.com/v1"

    state = _ChatState(session_id=session_id, kwargs=kwargs, remote=remote, origin=origin)
    async for event in _stream_rounds(state):
        yield event


_UNSET = object()  # stream_chat's parent_id default — "chain onto the active leaf"


async def stream_chat(
    message: str,
    session_id: str,
    image_b64: str | None = None,
    remote: bool = False,
    origin: str = "local",
    parent_id: int | None = _UNSET,
):
    """Yields SSE-style event dicts (see _stream_rounds for the shapes). chat()
    is a consumer of this — it accumulates the events into one ChatResult.

    Milestone BG — an explicit parent_id forks the conversation there
    (edit-and-resend attaches the new user message under the edited message's
    parent; None starts a new root); the default chains onto the active leaf.

    Milestone AU — the whole body (user-message save included, so history can't
    interleave) runs under _TURN_LOCK. The lock is held from the first __anext__
    until the generator finishes; consumers MUST aclose() the generator when they
    stop early (all three do: _collect_stream, /chat/stream, device streaming),
    which releases the lock deterministically instead of waiting on GC."""
    async with _TURN_LOCK:
        touch_activity()
        saved_text = message + _IMAGE_MARKER if image_b64 else message
        if parent_id is _UNSET:
            history = await memory.get_history(session_id)
            await memory.save_message(session_id, "user", saved_text)
        else:
            history = await memory.get_history_path(parent_id) if parent_id is not None else []
            await memory.save_message(session_id, "user", saved_text, parent_id=parent_id)

        # Zero-LLM shortcuts: a handful of simple, unambiguous actions (timers,
        # lights) skip the model entirely — same matcher for typed chat and
        # transcribed voice, since both arrive here as plain text. Image turns
        # never match (quick commands are text-only); everything else falls
        # through to the normal round loop unchanged.
        quick = None if image_b64 else await quick_commands.match_and_run(message)
        if quick is not None:
            tools_used = [quick.tool_name, *quick.additional_tools]
            await memory.save_message(session_id, "assistant", quick.reply, tools_used=tools_used)
            for tool_name in tools_used:
                await memory.log_tool_call(tool_name, origin, "", session_id=session_id)
            # _maybe_title's LLM-generated title would defeat the point of a
            # zero-LLM turn — name the session from the raw message instead,
            # same as _maybe_title's own no-LLM fallback.
            if not await memory.get_session_title(session_id):
                await memory.set_session_title(session_id, message.strip()[:_TITLE_MAX_CHARS])
            yield {"type": "token", "text": quick.reply}
            yield {
                "type": "done", "session_id": session_id,
                "tools_used": tools_used, "tool_details": [quick.reply],
                "images": [],
            }
            return

        async for event in _turn_events(message, session_id, history, image_b64, remote, origin):
            yield event


async def stream_retry(
    anchor_id: int,
    session_id: str,
    remote: bool = False,
    origin: str = "local",
):
    """Milestone BG — regenerate the reply to an existing user message
    (anchor_id). No new user message is saved; anchoring the active leaf at the
    anchor makes the fresh reply save as a sibling of the original, which lives
    on as an abandoned branch."""
    async with _TURN_LOCK:
        touch_activity()
        path = await memory.get_history_path(anchor_id, limit=_KEEP_RAW + 1)
        history, message = path[:-1], str(path[-1]["content"])
        await memory.set_active_leaf(session_id, anchor_id)
        async for event in _turn_events(message, session_id, history, None, remote, origin):
            yield event


_IMAGE_MARKER = "\n[image attached]"


async def _collect_stream(events) -> ChatResult:
    """Accumulate a _stream_rounds/stream_chat event stream into one ChatResult
    (Milestone O — the non-streaming interface is a consumer of the streaming
    one). Exceptions raised inside the generator propagate to the caller, same
    as the old non-streaming loop.

    Milestone AU — returning on a terminal event leaves the generator suspended
    at that yield; the finally acloses it so stream_chat's _TURN_LOCK releases
    now, not at GC time."""
    reply_parts: list[str] = []
    try:
        async for event in events:
            kind = event["type"]
            if kind == "token":
                reply_parts.append(event["text"])
            elif kind == "approval":
                return ChatResult(
                    session_id=event["session_id"],
                    approval=ApprovalRequest(id=event["id"], description=event["description"]),
                    tools_used=event["tools_used"],
                    tool_details=event["tool_details"],
                    images=event["images"],
                )
            elif kind in ("done", "error"):
                return ChatResult(
                    session_id=event["session_id"],
                    reply=event["message"] if kind == "error" else "".join(reply_parts),
                    tools_used=event["tools_used"],
                    tool_details=event["tool_details"],
                    images=event["images"],
                )
    finally:
        await events.aclose()
    raise RuntimeError("chat stream ended without a terminal event")


async def chat(
    message: str,
    session_id: str,
    image_b64: str | None = None,
    remote: bool = False,
    origin: str = "local",
) -> ChatResult:
    """Non-streaming interface — accumulates stream_chat's events into one
    ChatResult. Callers (POST /chat, /chat/image, device.py's typed-text path,
    the briefing loop) are unchanged."""
    return await _collect_stream(
        stream_chat(message, session_id, image_b64=image_b64, remote=remote, origin=origin)
    )


async def resolve_approval(approval_id: str, approved: bool) -> ChatResult:
    touch_activity()
    pending = _PENDING.pop(approval_id, None)
    # Milestone S — reject an expired entry even if the lazy sweep hasn't run
    # yet (no new approval since), so a stale _ChatState can never be resolved.
    if pending is None or time.monotonic() - pending.created_at > _PENDING_TTL_SECONDS:
        raise ValueError("No such pending approval — it may have expired or already been resolved.")

    tc = pending.tool_call
    name = tc.function.name
    args = json.loads(tc.function.arguments)

    # Milestone AU — the continuation is the rest of an interactive turn, so it
    # re-acquires the turn lock (the original stream released it when it ended
    # at the approval event). Waiting for the lock here is waiting on another
    # turn, never on a human.
    async with _TURN_LOCK:
        state = pending.state
        if approved:
            result = await _run_tool(name, args)
            state.tools_used.append(name)
            state.tool_details.append(_rich_detail(name, args))
            _append_tool_result(state, tc, name, result)
            await memory.log_tool_call(
                name, state.origin, _audit_detail(name, args), session_id=state.session_id
            )
        else:
            # Denial text is plain text, never the screenshot special-case payload —
            # append directly rather than through _append_tool_result.
            result = f"User denied permission to run {name}."
            state.kwargs["messages"].append({"role": "tool", "tool_call_id": tc.id, "content": result})
            await memory.log_tool_call(
                name, state.origin, _audit_detail(name, args), status="denied", session_id=state.session_id
            )

        next_pending = await _process_tool_calls(state, pending.remaining)
        if next_pending is not None:
            return next_pending
        return await _collect_stream(_stream_rounds(state))
