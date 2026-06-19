import asyncio
import uuid as uuid_mod
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import caldav
from icalendar import Calendar, Event

from config import get_settings


@lru_cache
def _get_calendar():
    settings = get_settings()
    client = caldav.DAVClient(
        url=f"http://127.0.0.1:{settings.calendar_port}",
        username="jarvis",
        password=settings.calendar_password,
    )
    principal = client.principal()
    calendars = principal.calendars()
    return next(c for c in calendars if c.name == "Jarvis")


def _create_event(title: str, start: str, end: str, description: str = "") -> str:
    cal = Calendar()
    cal.add("prodid", "-//Jarvis//EN")
    cal.add("version", "2.0")

    event = Event()
    uid = str(uuid_mod.uuid4())
    event.add("uid", uid)
    event.add("summary", title)
    event.add("dtstart", datetime.fromisoformat(start))
    event.add("dtend", datetime.fromisoformat(end))
    event.add("dtstamp", datetime.now(timezone.utc))
    if description:
        event.add("description", description)
    cal.add_component(event)

    _get_calendar().save_event(cal.to_ical())
    return uid


def _list_events(days_ahead: int = 7) -> str:
    now = datetime.now()
    end_dt = now + timedelta(days=days_ahead)
    events = _get_calendar().date_search(now, end_dt, expand=True)
    if not events:
        return "No upcoming events."

    lines = []
    for e in events:
        comp = e.icalendar_component
        title = str(comp.get("SUMMARY", "(no title)"))
        uid = str(comp.get("UID", ""))
        start_val = comp.get("DTSTART")
        end_val = comp.get("DTEND")
        start_str = str(start_val.dt) if start_val else "?"
        end_str = str(end_val.dt) if end_val else "?"
        desc = comp.get("DESCRIPTION")
        line = f"[{uid}] {title} — {start_str} to {end_str}"
        if desc:
            line += f"\n  {desc}"
        lines.append(line)

    return "\n".join(lines)


def _cancel_event(event_id: str) -> str:
    try:
        _get_calendar().event_by_uid(event_id).delete()
        return f"Cancelled event {event_id}."
    except Exception:
        return f"No event found with id {event_id}."


async def create_event(title: str, start: str, end: str, description: str = "") -> str:
    return await asyncio.to_thread(_create_event, title, start, end, description)


async def list_events(days_ahead: int = 7) -> str:
    return await asyncio.to_thread(_list_events, days_ahead)


async def cancel_event(event_id: str) -> str:
    return await asyncio.to_thread(_cancel_event, event_id)
