"""Milestone Y — voice timers ("set a 5-minute timer").

In-process asyncio.Task per timer, no DB — a timer that doesn't survive a
backend restart is acceptable (the _PENDING precedent); reminders remain the
durable option. Firing publishes a timer_done event through events.publish():
display devices and the HUD get the typed event (countdown pill, chime
notification), speaker devices get it spoken via Milestone AJ's announcer,
and Telegram gets a one-line ping. If nothing is connected when it fires,
the event is lost by design — no offline buffer for an ephemeral timer.
"""
import asyncio
import itertools
from datetime import datetime, timedelta

import activity
import events

_timers: dict[int, dict] = {}
_ids = itertools.count(1)


def _describe_duration(seconds: int) -> str:
    minutes, secs = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if minutes:
        parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    if secs or not parts:
        parts.append(f"{secs} second{'s' if secs != 1 else ''}")
    return " ".join(parts)


def _remaining_seconds(info: dict) -> int:
    return max(0, int((datetime.fromisoformat(info["ends_at"]) - datetime.now()).total_seconds()))


async def _fire(timer_id: int, duration_seconds: int) -> None:
    await asyncio.sleep(duration_seconds)
    info = _timers.pop(timer_id, None)
    if info is None:
        return  # cancelled in the same tick
    label = info["label"]
    message = f"Timer done{': ' + label if label else ''}"
    await activity.record(
        "timer", "Timer completed", message, "success",
        f"timer:{timer_id}:{info['ends_at']}",
    )
    await events.publish(
        {"type": "timer_done", "id": timer_id, "label": label, "message": message}
    )


async def set_timer(duration_seconds: int, label: str = "") -> str:
    duration_seconds = int(duration_seconds)
    if duration_seconds <= 0:
        return "Timer duration must be a positive number of seconds."
    timer_id = next(_ids)
    ends_at = (datetime.now() + timedelta(seconds=duration_seconds)).isoformat(timespec="seconds")
    _timers[timer_id] = {
        "id": timer_id,
        "label": label or "",
        "ends_at": ends_at,
        "task": asyncio.create_task(_fire(timer_id, duration_seconds)),
    }
    await events.publish({
        "type": "timer_set",
        "id": timer_id,
        "label": label or "",
        "ends_at": ends_at,
        "duration_seconds": duration_seconds,
    })
    named = f" for {label}" if label else ""
    return f"Timer {timer_id} set{named}: {_describe_duration(duration_seconds)}."


async def cancel_timer(timer_id: int) -> str:
    info = _timers.pop(int(timer_id), None)
    if info is None:
        return f"No active timer with id {timer_id}."
    info["task"].cancel()
    await events.publish({"type": "timer_cancelled", "id": info["id"], "label": info["label"]})
    named = f" ({info['label']})" if info["label"] else ""
    return f"Timer {info['id']}{named} cancelled."


def active_timers() -> list[dict]:
    """Milestone AZ — active timers for the Scheduled panel (read-only). No DB;
    a snapshot of the in-process dict, soonest-ending first."""
    return sorted(
        [{"id": i["id"], "label": i["label"], "ends_at": i["ends_at"]} for i in _timers.values()],
        key=lambda t: t["ends_at"],
    )


async def list_timers() -> str:
    if not _timers:
        return "No active timers."
    lines = []
    for info in _timers.values():
        named = f" — {info['label']}" if info["label"] else ""
        lines.append(f"Timer {info['id']}{named}: {_describe_duration(_remaining_seconds(info))} remaining")
    return "\n".join(lines)
