"""Zero-LLM command shortcuts — deterministic, instant, no model round-trip.

A small, explicitly-curated set of simple, unambiguous actions (timers,
smart-home on/off) that don't need judgment or tool-selection guesswork:
match_and_run() pattern-matches the raw message text and calls the
underlying tool function directly. It runs before anything reaches the LLM,
at the single choke point both chat and voice funnel through
(agent.stream_chat) — so a typed "/timer 5" in the HUD and a spoken "set a
five minute timer" through the wake-word voice loop hit the exact same
matcher and skip the model entirely. Anything that doesn't match falls
through to the normal chat path unchanged, so nothing here can break a
message that was never meant for it.

On top of the built-in patterns, Settings can register arbitrary custom
phrases (memory.py's custom_phrases table, backend/phrases_api.py) — an
exact, personal trigger like "daddy's home" mapped to a light/switch group,
for things that will never be a generic pattern worth hardcoding here.

Scope is deliberately narrow and MUST stay that way: only tools that are
already ungated (not in agent._APPROVAL_REQUIRED) and not remote-blocked are
eligible, since this bypasses the approval state machine and taint gate
entirely — enforced by tests/test_quick_commands.py against the registry,
not at runtime (the hot path stays a plain function call). Anything that
mutates the host, reads sensitive local data, or needs judgment belongs in
the normal tool-calling path, not here.
"""
import re
import time
from dataclasses import dataclass

import memory
import tools.homeassistant as ha_tool
import tools.spotify as spotify_tool
import tools.timers as timers_tool
from scenes_api import _run as run_scene


@dataclass(frozen=True)
class QuickResult:
    reply: str
    tool_name: str  # the underlying ToolDef name — for tools_used/audit parity with normal tool calls


    additional_tools: tuple[str, ...] = ()


# --- Timers --------------------------------------------------------------

_UNIT_SECONDS = {"second": 1, "sec": 1, "minute": 60, "min": 60, "hour": 3600, "hr": 3600}
_DURATION_RE = re.compile(
    r"(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>seconds?|secs?|minutes?|mins?|hours?|hrs?)\b", re.IGNORECASE
)
_LABEL_RE = re.compile(r"\b(?:for|named|called)\s+(.+)$", re.IGNORECASE)
_TIMER_CANCEL_RE = re.compile(r"^(?:/timers?\s+cancel|cancel\s+timer)\s+(?P<id>\d+)$", re.IGNORECASE)
_TIMER_LIST_PHRASES = {
    "/timers", "list timers", "list my timers", "what timers", "what timers are running",
    "show timers", "show my timers", "active timers",
}
_VOICE_HELP_PHRASES = {
    "what can i say", "what can i say to you", "what commands can i say",
    "what can you do", "voice help", "help with voice commands",
}

# A short context window makes pronouns in spoken follow-ups useful without
# turning ordinary ambient speech into a room-control channel. The native voice
# follow-up listener already gates this further behind a completed reply.
_LAST_LIGHT_TARGET: str | None = None
_LAST_LIGHT_CONTEXT_UNTIL = 0.0
_FOLLOWUP_SECONDS = 120


def _remember_lights(target: str | None) -> None:
    global _LAST_LIGHT_TARGET, _LAST_LIGHT_CONTEXT_UNTIL
    _LAST_LIGHT_TARGET = target
    _LAST_LIGHT_CONTEXT_UNTIL = time.monotonic() + _FOLLOWUP_SECONDS


def _duration_seconds(match: re.Match) -> int:
    unit = match.group("unit").lower().rstrip("s")
    return round(float(match.group("num")) * _UNIT_SECONDS[unit])


async def _match_timer_cancel(text: str) -> QuickResult | None:
    m = _TIMER_CANCEL_RE.match(text.strip())
    if not m:
        return None
    return QuickResult(await timers_tool.cancel_timer(int(m.group("id"))), "cancel_timer")


async def _match_timer_list(text: str) -> QuickResult | None:
    if text.strip().lower().rstrip(".!?") not in _TIMER_LIST_PHRASES:
        return None
    return QuickResult(await timers_tool.list_timers(), "list_timers")


async def _match_timer_set(text: str) -> QuickResult | None:
    is_slash = text.startswith("/timer")
    if not is_slash and not re.search(r"\btimer\b", text, re.IGNORECASE):
        return None
    body = text[len("/timer"):].strip() if is_slash else text

    dur = _DURATION_RE.search(body)
    if dur is not None:
        seconds = _duration_seconds(dur)
        label_m = _LABEL_RE.search(body[dur.end():])
    elif is_slash and body.strip().isdigit():
        # "/timer 5" — bare number in the compact form defaults to minutes.
        seconds = int(body.strip()) * 60
        label_m = None
    else:
        return None
    label = label_m.group(1).strip().rstrip(".!? ") if label_m else ""
    return QuickResult(await timers_tool.set_timer(seconds, label), "set_timer")


async def _match_voice_help(text: str) -> QuickResult | None:
    if text.strip().lower().rstrip(".!?") not in _VOICE_HELP_PHRASES:
        return None
    scenes = await memory.list_custom_phrases()
    configured = ", ".join(row["phrase"] for row in scenes[:5])
    scene_help = f" Your configured scenes are: {configured}." if configured else ""
    return QuickResult(
        "You can say a configured scene, turn lights on or off, set a timer, "
        "or ask a question. For this computer, say open Steam, Discord, or Spotify, "
        "then confirm. You can also say volume up, volume down, mute audio, or lock screen, then confirm."
        + scene_help,
        "voice_help",
    )


# --- Smart-home lights/switches -------------------------------------------

_LIGHTS_PATTERNS = [
    re.compile(r"^/lights?\s+(?P<action>on|off|toggle)(?:\s+(?P<name>.+))?$", re.IGNORECASE),
    re.compile(r"^turn\s+(?P<action>on|off)\s+(?:the\s+)?(?P<name>.*?)\s*lights?\.?$", re.IGNORECASE),
    re.compile(r"^turn\s+(?:the\s+)?(?P<name>.*?)\s*lights?\s+(?P<action>on|off)\.?$", re.IGNORECASE),
    re.compile(r"^switch\s+(?P<action>on|off)\s+(?:the\s+)?(?P<name>.*?)\s*lights?\.?$", re.IGNORECASE),
    re.compile(r"^lights?\s+(?P<action>on|off)$", re.IGNORECASE),
]


async def _match_lights(text: str) -> QuickResult | None:
    stripped = text.strip()
    for rx in _LIGHTS_PATTERNS:
        m = rx.match(stripped)
        if not m:
            continue
        name = (m.groupdict().get("name") or "").strip() or None
        reply = await ha_tool.find_and_control(name, m.group("action").lower())
        _remember_lights(name)
        return QuickResult(reply, "control_device")
    return None


# --- Custom user-defined phrases ------------------------------------------

# Natural ways someone asks for a named dorm scene.  These do not create a
# scene or guess at devices: they only resolve to its canonical phrase after
# the user has explicitly registered that phrase in Settings.
_SCENE_ALIASES = {
    "gaming mode": ("gaming room", "game time", "game mode"),
    "study mode": ("study room", "focus mode", "study time"),
    "movie mode": ("movie room", "movie time", "movie night"),
    "bedtime": ("bed mode", "night mode", "good night"),
}
_SCENE_REQUEST_RE = re.compile(
    r"^(?:(?:change|switch|turn)\s+(?:to|on)\s+(?:the\s+)?)?(?P<scene>.+)$",
    re.IGNORECASE,
)


def _scene_candidates(text: str) -> tuple[str, ...]:
    """Return the literal phrase first, then its configured-scene aliases."""
    normalized = " ".join(text.strip().lower().rstrip(".!?").split())
    match = _SCENE_REQUEST_RE.match(normalized)
    scene = match.group("scene") if match else normalized
    for canonical, aliases in _SCENE_ALIASES.items():
        if scene == canonical or scene in aliases:
            return (text, canonical)
    return (text,)


async def _match_custom_phrase(text: str) -> QuickResult | None:
    """Settings-managed exact-phrase triggers ("daddy's home" → the Govee
    lights on) — checked first since they're a deliberate, specific user
    config, not a fallback pattern."""
    row = None
    for candidate in _scene_candidates(text):
        row = await memory.find_custom_phrase(candidate)
        if row is not None:
            break
    if row is None:
        return None
    replies: list[str] = []
    tool_names: list[str] = []
    if row["action"] != "none":
        replies.append(await ha_tool.set_scene_light_state(
            row["device_filter"] or None, row["action"], row.get("brightness_pct"), row.get("rgb_color", "")
        ))
        tool_names.append("control_device")
        _remember_lights(row["device_filter"] or None)
    if row["spotify_query"]:
        replies.append(await spotify_tool.spotify_play(row["spotify_query"]))
        tool_names.append("spotify_play")
    if not replies:
        return None
    return QuickResult(" ".join(replies), tool_names[0], tuple(tool_names[1:]))


async def _match_room_scene(text: str) -> QuickResult | None:
    scene = None
    for candidate in _scene_candidates(text):
        scene = await memory.find_room_scene_trigger(candidate)
        if scene is not None:
            break
    if scene is None:
        return None
    for action in scene["actions"]:
        if action.get("kind") == "lights":
            _remember_lights(action.get("target") or None)
            break
    return QuickResult(f"{scene['name']}. " + " ".join(await run_scene(scene)), "run_scene")


_FOLLOWUP_COLORS = {"blue": "0,120,255", "red": "255,40,30", "green": "20,220,100", "purple": "155,80,255", "warm": "255,140,60", "white": "255,255,255"}


async def _match_light_followup(text: str) -> QuickResult | None:
    if time.monotonic() > _LAST_LIGHT_CONTEXT_UNTIL:
        return None
    normalized = " ".join(text.lower().strip().rstrip(".!?").split())
    color = next((value for name, value in _FOLLOWUP_COLORS.items() if re.fullmatch(rf"(?:make (?:it|them) )?{name}(?: please)?", normalized)), None)
    if color:
        return QuickResult(await ha_tool.set_scene_light_state(_LAST_LIGHT_TARGET, "on", None, color), "control_device")
    levels = {"a little dimmer": 35, "dimmer": 35, "brighter": 85, "a little brighter": 70, "full brightness": 100}
    if normalized in levels:
        return QuickResult(await ha_tool.set_scene_light_state(_LAST_LIGHT_TARGET, "on", levels[normalized]), "control_device")
    if normalized in {"turn it off", "turn them off", "turn those off", "actually cancel"}:
        return QuickResult(await ha_tool.find_and_control(_LAST_LIGHT_TARGET, "off"), "control_device")
    return None


# Order matters: the user's own custom phrases first, then more specific
# built-in patterns (cancel/list) before the looser "contains the word timer"
# set-timer matcher.
_MATCHERS = [
    _match_light_followup, _match_room_scene, _match_custom_phrase, _match_voice_help, _match_timer_cancel, _match_timer_list, _match_timer_set, _match_lights,
]


async def match_and_run(text: str) -> QuickResult | None:
    text = text.strip()
    if not text:
        return None
    for matcher in _MATCHERS:
        result = await matcher(text)
        if result is not None:
            return result
    return None
