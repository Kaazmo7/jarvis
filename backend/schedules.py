"""Milestone Z — recurring scheduled tasks (cron for run_task).

Briefings are fixed-shape and reminders are one-shot; this closes the "every
Friday, summarize my week's spending" gap. A schedule is a prompt plus a simple
recurrence — `daily@HH:MM` or `weekly@day@HH:MM` (day = mon..sun), deliberately
not full cron syntax — stored in the scheduled_tasks table with a precomputed
next_run_at. The lifespan loop (main.py, always on — no rows means no work)
launches due schedules through the existing run_task machinery
(agent.launch_task), so results arrive as ordinary task_result events with all
of that loop's restrictions (ungated tools only, timeout, taint refuse-mode).

Creation happens via the schedule_task chat tool — approval-gated AND
remote-blocked, because a schedule mints future autonomous runs and therefore
inherits run_task's Milestone R posture. Managing (pause/delete) is Settings
only, via schedules_api.py.
"""
import asyncio
import logging
from datetime import datetime, timedelta

import agent
import memory

log = logging.getLogger("jarvis.schedules")

_TICK_SECONDS = 60

_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

_FORMAT_HELP = (
    "Invalid schedule '{spec}'. Use 'daily@HH:MM' or 'weekly@day@HH:MM' "
    "(day = mon..sun, 24-hour time), e.g. 'daily@08:00' or 'weekly@fri@17:30'."
)


def _parse(spec: str) -> tuple[str, str, int, int]:
    """Returns (kind, day, hour, minute); day is "" for daily. Raises ValueError
    with a user-facing message on anything malformed."""
    parts = spec.strip().lower().split("@")
    try:
        if len(parts) == 2 and parts[0] == "daily":
            day = ""
        elif len(parts) == 3 and parts[0] == "weekly" and parts[1] in _DAYS:
            day = parts[1]
        else:
            raise ValueError
        hour, minute = parts[-1].split(":")
        hour, minute = int(hour), int(minute)
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError
    except ValueError:
        raise ValueError(_FORMAT_HELP.format(spec=spec)) from None
    return parts[0], day, hour, minute


def next_run(spec: str, after: datetime | None = None) -> str:
    """Next occurrence strictly after `after` (default now), as a local ISO
    string — the reminders.fire_at convention, lexicographically comparable."""
    after = after or datetime.now()
    kind, day, hour, minute = _parse(spec)
    candidate = after.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if kind == "weekly":
        candidate += timedelta(days=(_DAYS.index(day) - candidate.weekday()) % 7)
        if candidate <= after:
            candidate += timedelta(days=7)
    elif candidate <= after:
        candidate += timedelta(days=1)
    return candidate.isoformat(timespec="seconds")


async def schedule_task(prompt: str, schedule: str) -> str:
    schedule = schedule.strip().lower()
    try:
        first = next_run(schedule)
    except ValueError as e:
        return str(e)
    schedule_id = await memory.create_schedule(prompt, schedule, first)
    return (
        f"Schedule {schedule_id} created: '{prompt}' runs {schedule} "
        f"(next at {first}). Manage it from Settings."
    )


async def run_once() -> None:
    for row in await memory.get_due_schedules():
        # Advance next_run_at BEFORE launching — a crash or a task outliving
        # the tick can never double-fire the same occurrence.
        await memory.advance_schedule(row["id"], next_run(row["schedule"]))
        await agent.launch_task(row["prompt"], origin="schedule")
        log.info("schedule %d launched: %s", row["id"], row["schedule"])


async def run() -> None:
    """Lifespan background task (main.py). Always on — the due check is one
    cheap SELECT and rows only exist once the user creates a schedule."""
    while True:
        try:
            await asyncio.sleep(_TICK_SECONDS)
            await run_once()
        except asyncio.CancelledError:
            return
        except Exception:
            log.exception("schedule launch failed")
