import asyncio
import base64
import math
import subprocess
import sys
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated

import requests as _requests
from fastapi import Depends, FastAPI, Form, Header, HTTPException, Request, UploadFile, WebSocket, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

import json

import activity
import agent
import calendar_server
import device
import llm
import events
import heartbeat
import game_mode
import local_voice
import memory
import performance
import schedules
import secrets_store
import skills
import sleep_memory
import telegram
import update_check
import version
import voice
import webhooks
from tools import timers as timers_tool
from tools import homeassistant as homeassistant_tool
from scenes_api import _run as run_scene
from agent import setup_llm
from sse_starlette.sse import EventSourceResponse
from auth import decode_token, get_current_user, remote_bootstrap_blocked, router as auth_router
from config import Settings, get_settings, install_root
from ratelimit import came_via_tunnel, limiter
from devices_api import router as devices_router
from desk_api import router as desk_router
from memory_api import router as memory_router
from phrases_api import router as phrases_router
from schedules_api import router as schedules_router
from scenes_api import router as scenes_router
from setup_api import router as setup_router
from room_api import router as room_router
from routines_api import router as routines_router
from transfer_api import router as transfer_router
from webhooks_api import router as webhooks_router
import workspace
from media_api import router as media_router
from organizer_api import router as organizer_router
from workspace import router as workspace_router

# Single-user app, no conversation-list UI — one continuous session rather than
# a fresh uuid per page load (which made history/summarization meaningless).
DEFAULT_SESSION_ID = "main"

_BACKEND_DIR = Path(__file__).parent


def _radicale_ready(port: int, instance_id: str) -> bool:
    try:
        response = _requests.get(f"http://127.0.0.1:{port}/", timeout=1, allow_redirects=False)
        return response.headers.get(calendar_server.READY_HEADER) == instance_id
    except _requests.RequestException:
        return False


async def _wait_for_radicale(
    proc: subprocess.Popen, port: int, instance_id: str, timeout: float = 15.0,
) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        if proc.poll() is not None:
            raise RuntimeError(f"Radicale exited during startup (code {proc.returncode})")
        if await asyncio.to_thread(_radicale_ready, port, instance_id) and proc.poll() is None:
            return
        if loop.time() >= deadline:
            raise RuntimeError(f"Radicale did not start within {timeout:.0f}s")
        await asyncio.sleep(0.3)


def _warn_if_using_default_secrets(settings: Settings) -> None:
    if settings.jwt_secret == Settings.model_fields["jwt_secret"].default:
        print("WARNING: JWT_SECRET is still the default — set a real one before exposing this to a network.")
    if settings.jarvis_password == Settings.model_fields["jarvis_password"].default:
        print("WARNING: JARVIS_PASSWORD is still the default — set a real one before exposing this to a network.")


_BRIEFING_PROMPT = (
    "Generate a morning briefing for the user. Include: today's calendar events "
    "(list_events), pending tasks (list_tasks), unread email (list_inbox), and the "
    "current weather (get_weather). Keep it concise and readable — a few short "
    "sections, not a wall of text. Do not ask follow-up questions."
)


async def _briefing_loop() -> None:
    """Phase 34 — fires once per day at the first minute-check on or after
    BRIEFING_TIME (local). last_fired starts empty so a backend started after
    briefing time still delivers that day's briefing (catch-up — the tray app
    autostarts at login, usually after 08:00)."""
    last_fired = ""
    while True:
        try:
            await asyncio.sleep(60)
            settings = get_settings()
            now = datetime.now()
            today = now.strftime("%Y-%m-%d")
            if last_fired == today or now.strftime("%H:%M") < settings.briefing_time:
                continue
            last_fired = today
            result = await agent.chat(_BRIEFING_PROMPT, session_id=DEFAULT_SESSION_ID)
            # A background task can't wait on a human — deny any approval-gated
            # tool the model tries so the loop continues without it.
            while result.approval is not None:
                result = await agent.resolve_approval(result.approval.id, approved=False)
            if result.reply:
                briefing_id = await memory.create_briefing(result.reply)
                await activity.record(
                    "briefing", "Morning briefing", result.reply, "info",
                    f"briefing:{briefing_id}",
                )
                events.notify()
        except asyncio.CancelledError:
            return
        except Exception as e:
            print(f"WARNING: briefing generation failed: {e}")


_BACKUP_INTERVAL_SECONDS = 24 * 3600
_BACKUP_KEEP = 7


async def _backup_loop() -> None:
    """Milestone I — consistent DB snapshot on startup then every 24h, keeping
    the last _BACKUP_KEEP. VACUUM INTO, no torn-file risk. On by default."""
    while True:
        try:
            settings = get_settings()
            await memory.backup_db(memory.resolve_backup_dir(settings), _BACKUP_KEEP)
            await asyncio.sleep(_BACKUP_INTERVAL_SECONDS)
        except asyncio.CancelledError:
            return
        except Exception as e:
            print(f"WARNING: DB backup failed: {e}")
            await asyncio.sleep(3600)  # back off, retry in an hour


async def _routines_loop() -> None:
    """Evaluate enabled dorm routines without an LLM or a separate scheduler.

    Supported schedule text is deliberately human-editable: ``07:30 weekdays``,
    ``20:00 weekends``, or ``23:30 daily``. Presence conditions are similarly
    explicit: ``when occupancy is detected`` and ``after N minutes without
    motion``. Each time routine runs at most once per local calendar day.
    """
    import re
    last_run: dict[int, str] = {}
    absent_since: datetime | None = None
    while True:
        try:
            now = datetime.now()
            sensors = await homeassistant_tool.discover_room_status()
            presence = [s for s in sensors if s["kind"] in {"occupancy", "motion"}]
            occupied = any(s["state"].lower() == "on" for s in presence)
            if presence:
                absent_since = None if occupied else absent_since or now
            for routine in await memory.list_routines():
                if not routine["enabled"] or last_run.get(routine["id"]) == now.date().isoformat():
                    continue
                schedule = routine["schedule"].strip().lower()
                time_match = re.fullmatch(r"(\d{1,2}:\d{2})\s+(daily|weekdays|weekends)", schedule)
                scheduled_now = False
                if time_match:
                    weekdays = time_match.group(2)
                    allowed = weekdays == "daily" or (weekdays == "weekdays" and now.weekday() < 5) or (weekdays == "weekends" and now.weekday() >= 5)
                    scheduled_now = allowed and now.strftime("%H:%M") == time_match.group(1).zfill(5)
                condition = routine["condition"].lower()
                presence_now = condition == "when occupancy is detected" and occupied
                absent_match = re.fullmatch(r"after (\d+) minutes without motion", condition)
                absent_now = bool(absent_match and absent_since and (now - absent_since).total_seconds() >= int(absent_match.group(1)) * 60)
                if not (scheduled_now or presence_now or absent_now):
                    continue
                scene = await memory.find_room_scene_trigger(routine["scene_trigger"])
                last_run[routine["id"]] = now.date().isoformat()
                if scene is None:
                    await activity.record("routine", f"Routine needs a scene: {routine['name']}", f"Create a scene with trigger “{routine['scene_trigger']}”.", "warning", f"routine-missing:{routine['id']}:{last_run[routine['id']]}")
                else:
                    results = await run_scene(scene)
                    await activity.record("routine", f"Routine ran: {routine['name']}", " ".join(results), "info", f"routine:{routine['id']}:{last_run[routine['id']]}")
                events.notify()
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            print(f"WARNING: routine evaluation failed: {exc}")
            await asyncio.sleep(60)


# How far a conditional reminder is pushed back when its condition isn't true
# yet — re-evaluating an LLM call on every 30s tick would be wasteful.
_CONDITION_RECHECK_SECONDS = 300

# Timed tick for the events loop — covers time-scheduled reminders coming due,
# same latency the old 30s frontend poll had. Insert-time deliverables
# (briefings, task results, monitor alerts) wake it immediately via
# events.notify() instead.
_EVENTS_TICK_SECONDS = 30


async def _push_due_events() -> None:
    """Drain undelivered deliverables and publish them as typed events. Only
    call with a subscriber connected — the get_due_* calls mark rows delivered."""
    for r in await memory.get_due_reminders():
        await activity.record(
            "reminder", "Reminder", r["message"], "info", f"reminder:{r['id']}"
        )
        await events.publish({"type": "reminder", **r})
    for r in await memory.get_due_conditional_reminders():
        if await agent.evaluate_condition(r["condition"]):
            await memory.mark_reminder_delivered(r["id"])
            await activity.record(
                "reminder", "Reminder", r["message"], "info", f"reminder:{r['id']}"
            )
            await events.publish(
                {"type": "reminder", "id": r["id"], "message": r["message"], "fire_at": r["fire_at"]}
            )
        else:
            next_check = (datetime.now() + timedelta(seconds=_CONDITION_RECHECK_SECONDS)).isoformat()
            await memory.requeue_reminder(r["id"], next_check)
    for b in await memory.get_due_briefings():
        await activity.record(
            "briefing", "Morning briefing", b["content"], "info", f"briefing:{b['id']}"
        )
        await events.publish({"type": "briefing", **b})
    for t in await memory.get_due_task_results():
        await activity.record_task_result(t)
        await events.publish({"type": "task_result", **t})


async def _events_loop() -> None:
    """Milestone A — pushes deliverables to /events subscribers. With nobody
    connected, rows stay undelivered in the DB (the offline buffer) and are
    flushed when a client connects (the endpoint notify()s on connect)."""
    while True:
        try:
            await events.wait_for_work(_EVENTS_TICK_SECONDS)
            if events.has_subscribers():
                await _push_due_events()
        except asyncio.CancelledError:
            return
        except Exception as e:
            # Back off — if the failure is in wait_for_work itself, retrying
            # immediately would hot-spin the loop.
            print(f"WARNING: event delivery failed: {e}")
            await asyncio.sleep(5)


async def _sweep_interrupted_tasks() -> None:
    """Milestone AN — at startup, any leftover running_tasks row is an
    autonomous task whose process died mid-run (launch_task INSERTs, the wrapper
    DELETEs on completion). Convert each into an "interrupted" task_result so the
    interruption arrives through the normal channel (HUD, devices, Telegram)
    instead of vanishing. Deliberately NO auto-relaunch — the task's tools aren't
    idempotent, so the user re-runs it from the interruption message if wanted."""
    orphans = await memory.get_running_tasks()
    for row in orphans:
        result_id = await memory.create_task_result(
            row["goal"], "interrupted by a backend restart before it could finish", "warning"
        )
        await activity.record_task_result({
            "id": result_id, "goal": row["goal"],
            "content": "interrupted by a backend restart before it could finish",
            "status": "warning",
        })
        await memory.delete_running_task(row["id"])
    if orphans:
        events.notify()


async def _stop_radicale(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        await asyncio.to_thread(proc.wait, timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        await asyncio.to_thread(proc.wait)


async def _start_calendar(settings: Settings) -> subprocess.Popen | None:
    root = install_root() if getattr(sys, "frozen", False) else _BACKEND_DIR
    proc = None
    instance_id = uuid.uuid4().hex
    try:
        config_path = calendar_server.prepare_config(
            root / "calendar_data", settings.calendar_port, settings.calendar_password, instance_id,
        )
        proc = subprocess.Popen(
            calendar_server.command(config_path), cwd=config_path.parent, stdout=subprocess.DEVNULL,
        )
        await _wait_for_radicale(proc, settings.calendar_port, instance_id)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"WARNING: Could not start the calendar server: {error}")
        if proc is not None:
            await _stop_radicale(proc)
        return None

    import caldav

    try:
        client = caldav.DAVClient(
            url=f"http://127.0.0.1:{settings.calendar_port}",
            username="jarvis",
            password=settings.calendar_password,
        )
        principal = await asyncio.to_thread(client.principal)
        calendars = await asyncio.to_thread(principal.calendars)
        if not any(calendar.name == "Jarvis" for calendar in calendars):
            await asyncio.to_thread(principal.make_calendar, name="Jarvis", cal_id="jarvis")
    except Exception as error:
        print(f"WARNING: Could not ensure Jarvis calendar: {error}")
    return proc


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    setup_llm(settings)
    _warn_if_using_default_secrets(settings)
    # Milestone AR — if enabled, move any plaintext secrets still in .env into
    # the OS credential store (idempotent; already-migrated secrets are skipped).
    if settings.secrets_in_keyring:
        migrated = secrets_store.migrate()
        if migrated:
            print(f"Secured {len(migrated)} secret(s) into the credential store: {', '.join(migrated)}")
    await memory.init_db()

    app.state.radicale = await _start_calendar(settings) if settings.calendar_password else None

    # Milestone AB — catch up the vector store on any notes/facts saved while
    # semantic memory was off (idempotent; skips already-indexed refs).
    if settings.semantic_memory_enabled:
        import semantic

        indexed = await semantic.backfill()
        if indexed:
            print(f"Semantic memory: backfilled {indexed} note(s)/fact(s).")

    app.state.screen_monitor = agent.start_screen_monitor()
    app.state.system_monitor = agent.start_system_monitor()
    events.reset()
    workspace.reset()
    # Milestone AN — surface any run_task the process died mid-run as an
    # "interrupted" task_result before the delivery loop starts.
    await _sweep_interrupted_tasks()
    app.state.events_loop = asyncio.create_task(_events_loop())
    app.state.briefing_scheduler = (
        asyncio.create_task(_briefing_loop()) if settings.briefing_enabled else None
    )
    app.state.local_voice = (
        asyncio.create_task(local_voice.run(DEFAULT_SESSION_ID))
        if settings.local_voice_enabled else None
    )
    app.state.voice_prewarm = (
        asyncio.create_task(voice.prewarm()) if settings.voice_prewarm_enabled else None
    )
    app.state.backup_loop = (
        asyncio.create_task(_backup_loop()) if settings.backup_enabled else None
    )
    # Milestone W — Telegram bridge; long-poll loop only when a bot token exists
    app.state.telegram = (
        asyncio.create_task(telegram.run(DEFAULT_SESSION_ID))
        if settings.telegram_bot_token else None
    )
    # Milestone AF — sleep-time memory consolidation while idle
    app.state.sleep_memory = (
        asyncio.create_task(sleep_memory.run()) if settings.sleep_memory_enabled else None
    )
    # Milestone AG — heartbeat checks over the checklist note
    app.state.heartbeat = (
        asyncio.create_task(heartbeat.run()) if settings.heartbeat_enabled else None
    )
    # Milestone Z — recurring scheduled tasks; always on (no rows = no work)
    app.state.schedules_loop = asyncio.create_task(schedules.run())
    app.state.game_mode = asyncio.create_task(game_mode.run())
    app.state.routines_loop = asyncio.create_task(_routines_loop())
    # Milestone AQ — daily update check; always created, no-op when disabled/dev
    app.state.update_check = asyncio.create_task(update_check.run())

    yield

    monitors = [
        app.state.screen_monitor, app.state.system_monitor, app.state.events_loop,
        app.state.schedules_loop, app.state.routines_loop, app.state.game_mode, app.state.update_check,
    ]
    if app.state.voice_prewarm is not None:
        monitors.append(app.state.voice_prewarm)
    if app.state.briefing_scheduler is not None:
        monitors.append(app.state.briefing_scheduler)
    if app.state.local_voice is not None:
        monitors.append(app.state.local_voice)
    if app.state.backup_loop is not None:
        monitors.append(app.state.backup_loop)
    if app.state.telegram is not None:
        monitors.append(app.state.telegram)
    if app.state.sleep_memory is not None:
        monitors.append(app.state.sleep_memory)
    if app.state.heartbeat is not None:
        monitors.append(app.state.heartbeat)
    for monitor in monitors:
        monitor.cancel()
        try:
            await monitor
        except asyncio.CancelledError:
            pass

    await workspace.shutdown_terminal()

    if app.state.radicale is not None:
        await _stop_radicale(app.state.radicale)


app = FastAPI(title="Jarvis", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

settings = get_settings()

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(setup_router)
app.include_router(devices_router)
app.include_router(desk_router)
app.include_router(memory_router)
app.include_router(phrases_router)
app.include_router(room_router)
app.include_router(routines_router)
app.include_router(transfer_router)
app.include_router(schedules_router)
app.include_router(scenes_router)
app.include_router(webhooks_router)
app.include_router(workspace_router)
app.include_router(media_router)
app.include_router(organizer_router)


@app.get("/metrics/performance")
async def performance_metrics(_user: Annotated[str, Depends(get_current_user)]):
    """Live STT, TTS, and Home Assistant timings for the current process."""
    return {"stages": performance.snapshot()}


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None  # omit to start a new session


class ApproveRequest(BaseModel):
    approval_id: str
    approved: bool


class SpeakRequest(BaseModel):
    text: str


class ChatResponse(BaseModel):
    response: str = ""
    session_id: str  # always returned so the client can continue the session
    approval_id: str | None = None
    approval_description: str | None = None
    tools_used: list[str] = []
    tool_details: list[str] = []  # index-aligned with tools_used; live-session only, never persisted
    images: list[str] = []  # base64 PNGs from generate_image


def _to_response(result: agent.ChatResult) -> ChatResponse:
    if result.approval:
        return ChatResponse(
            session_id=result.session_id,
            approval_id=result.approval.id,
            approval_description=result.approval.description,
            tools_used=result.tools_used,
            tool_details=result.tool_details,
        )
    return ChatResponse(
        response=result.reply or "", session_id=result.session_id,
        tools_used=result.tools_used, tool_details=result.tool_details, images=result.images,
    )


@app.get("/health")
async def health(request: Request):
    # Reveal "still on default credentials" ONLY to a local caller (desktop app /
    # first-run browser), never to a public-tunnel visitor — otherwise /health
    # would advertise that admin/changeme works. Lets the login page hint the
    # default login on a genuinely fresh install without leaking it off-machine.
    settings = get_settings()
    setup_needed = not came_via_tunnel(request.headers) and (
        settings.jarvis_password == Settings.model_fields["jarvis_password"].default
        or settings.jwt_secret == Settings.model_fields["jwt_secret"].default
    )
    return {
        "status": "ok",
        **version.get_version(),
        "update": update_check.get_status(),
        "voice": voice.warmup_status(),
        "setup_needed": setup_needed,
    }


@app.get("/me")
async def me(username: Annotated[str, Depends(get_current_user)]):
    return {"username": username}


@app.get("/diagnostics")
async def diagnostics(user: Annotated[str, Depends(get_current_user)]) -> dict:
    """Copy-pasteable status dump for troubleshooting — version, platform, brain,
    update status, and the tail of the supervisor log. Backs the Settings "Copy
    diagnostics" button so a user can report a problem without a helper present.
    Deliberately carries no secrets (keys/tokens are never included)."""
    import platform as _platform

    from supervisor import _LOG_FILE

    settings = get_settings()
    ver = version.get_version()
    upd = update_check.get_status()
    brain = settings.llm_provider
    if settings.llm_provider == "ollama":
        brain += f" / {settings.ollama_model}"
    elif settings.llm_provider == "claude":
        brain += f" / {settings.anthropic_model}"

    lines = [
        f"Jarvis {ver['version']}" + (f" (build {ver['build_date']})" if ver["build_date"] else " (dev build)"),
        f"OS: {_platform.platform()}",
        f"Python: {_platform.python_version()}",
        f"Brain: {brain}",
        "Update: " + (f"{upd['latest']} available" if upd["available"] else "up to date / not checked"),
        "",
        "--- supervisor log (recent) ---",
    ]
    try:
        log_lines = _LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
        lines.extend(log_lines[-30:] or ["(log is empty)"])
    except OSError:
        lines.append("(no supervisor log found — running without the supervisor)")
    return {"text": "\n".join(lines)}


@app.websocket("/device")
async def device_ws(websocket: WebSocket):
    """Milestone B — the device protocol socket (see device.py for the wire
    protocol). Replaces both /events (Milestone A) and /voice/listen (Phase 10)."""
    settings = get_settings()
    # Device sockets decode a JWT directly rather than going through the HTTP
    # dependency.  Apply the same fresh-install remote lockout here so the
    # documented default JWT secret cannot mint a remote device connection.
    if remote_bootstrap_blocked(websocket.headers, settings):
        await websocket.close(code=1008)
        return
    token = websocket.query_params.get("token")
    if not token:
        await websocket.close(code=1008)
        return
    try:
        payload = decode_token(token, settings)
        # A device token (Milestone F) is revocable: its jti must still be in the
        # device_tokens table. User tokens (no "device" scope) skip the DB check.
        if payload.get("scope") == "device" and not await memory.device_token_exists(
            payload.get("jti", "")
        ):
            raise HTTPException(status_code=401, detail="revoked")
    except HTTPException:
        await websocket.close(code=1008)
        return

    await websocket.accept()
    await device.handle(websocket, DEFAULT_SESSION_ID)


@app.post("/chat", response_model=ChatResponse)
@limiter.limit("30/minute")
async def chat(
    request: Request,
    body: ChatRequest,
    username: Annotated[str, Depends(get_current_user)],
):
    session_id = body.session_id or DEFAULT_SESSION_ID
    remote = came_via_tunnel(request.headers)
    try:
        result = await agent.chat(
            body.message, session_id, remote=remote, origin=("remote" if remote else "local")
        )
        return _to_response(result)
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=llm.friendly_error(e))


@app.post("/chat/image", response_model=ChatResponse)
@limiter.limit("30/minute")
async def chat_image(
    request: Request,
    image: UploadFile,
    username: Annotated[str, Depends(get_current_user)],
    message: str = Form(...),
    session_id: str | None = Form(None),
):
    sid = session_id or DEFAULT_SESSION_ID
    remote = came_via_tunnel(request.headers)
    try:
        image_b64 = base64.b64encode(await image.read()).decode("ascii")
        result = await agent.chat(
            message, sid, image_b64=image_b64, remote=remote,
            origin=("remote" if remote else "local"),
        )
        return _to_response(result)
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=llm.friendly_error(e))


async def _hud_chat_stream(stream, session_id: str):
    """Milestone AU — the /chat/stream event source (Milestone BG: also serves
    /chat/retry and /chat/edit, which build their own agent stream). Tracks what
    the client actually saw so an abandoned stream (stop button, closed tab)
    leaves history matching the screen: the partial reply is saved with the same
    "[interrupted]" marker the voice barge-in path uses. The finally acloses
    the stream so its turn lock releases now, not at GC time."""
    shown: list[str] = []
    tools: list[str] = []
    settled = False
    try:
        async for event in stream:
            if event["type"] == "token":
                shown.append(event["text"])
            elif event["type"] == "tool":
                tools.append(event["name"])
            elif event["type"] in ("done", "error", "approval"):
                settled = True
            yield {"data": json.dumps(event)}
    except (asyncio.CancelledError, GeneratorExit):
        if not settled and shown:
            # A real disconnect cancels this frame through an anyio cancel
            # scope that re-cancels EVERY await in it (verified live: a plain
            # await here died before the INSERT landed). Run the save as its
            # own task — immune to the scope — and shield the wait; if the
            # wait is re-cancelled the task still completes on the loop.
            save = asyncio.ensure_future(
                memory.save_message(
                    session_id, "assistant", "".join(shown) + " [interrupted]",
                    tools_used=tools or None,
                )
            )
            try:
                await asyncio.shield(save)
            except (asyncio.CancelledError, GeneratorExit):
                pass
        raise
    except Exception as e:
        yield {"data": json.dumps({"type": "error", "message": llm.friendly_error(e), "session_id": session_id})}
    finally:
        await stream.aclose()


@app.post("/chat/stream")
@limiter.limit("30/minute")
async def chat_stream(
    request: Request,
    body: ChatRequest,
    username: Annotated[str, Depends(get_current_user)],
):
    session_id = body.session_id or DEFAULT_SESSION_ID
    remote = came_via_tunnel(request.headers)
    stream = agent.stream_chat(
        body.message, session_id, remote=remote, origin=("remote" if remote else "local")
    )
    return EventSourceResponse(_hud_chat_stream(stream, session_id))


class RetryRequest(BaseModel):
    message_id: int


class EditRequest(BaseModel):
    message_id: int
    message: str


class BranchRequest(BaseModel):
    message_id: int


@app.post("/chat/retry")
@limiter.limit("30/minute")
async def chat_retry(
    request: Request,
    body: RetryRequest,
    username: Annotated[str, Depends(get_current_user)],
):
    """Milestone BG — regenerate a reply as a sibling branch. message_id may be
    the assistant message to redo (its parent user message becomes the anchor)
    or the user message itself; the original reply is preserved off-path."""
    msg = await memory.get_message(body.message_id)
    if msg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such message")
    if msg["role"] == "user":
        anchor = msg
    else:
        anchor = await memory.get_message(msg["parent_id"]) if msg["parent_id"] else None
        if anchor is None or anchor["role"] != "user":
            # A proactive push (reminder, briefing) has no user turn to redo.
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Only replies to a user message can be retried",
            )
    remote = came_via_tunnel(request.headers)
    stream = agent.stream_retry(
        anchor["id"], msg["session_id"], remote=remote,
        origin=("remote" if remote else "local"),
    )
    return EventSourceResponse(_hud_chat_stream(stream, msg["session_id"]))


@app.post("/chat/edit")
@limiter.limit("30/minute")
async def chat_edit(
    request: Request,
    body: EditRequest,
    username: Annotated[str, Depends(get_current_user)],
):
    """Milestone BG — edit-and-resend: the new text becomes a sibling of the
    edited user message (same parent), and a fresh reply is generated. The
    original message and its replies survive as a branch."""
    text = body.message.strip()
    if not text:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Message cannot be empty")
    old = await memory.get_message(body.message_id)
    if old is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such message")
    if old["role"] != "user":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Only user messages can be edited"
        )
    remote = came_via_tunnel(request.headers)
    stream = agent.stream_chat(
        text, old["session_id"], remote=remote,
        origin=("remote" if remote else "local"), parent_id=old["parent_id"],
    )
    return EventSourceResponse(_hud_chat_stream(stream, old["session_id"]))


@app.post("/chat/branch")
async def chat_branch(
    body: BranchRequest,
    username: Annotated[str, Depends(get_current_user)],
):
    """Milestone BG — switch the transcript to the branch containing message_id
    (descending to that branch's newest tip) and return the new active path."""
    msg = await memory.get_message(body.message_id)
    if msg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such message")
    leaf = await memory.resolve_branch_leaf(msg["id"])
    await memory.set_active_leaf(msg["session_id"], leaf)
    return {
        "session_id": msg["session_id"],
        "messages": await memory.get_history_with_times(msg["session_id"]),
    }


@app.post("/chat/approve", response_model=ChatResponse)
@limiter.limit("30/minute")
async def approve(
    request: Request,
    body: ApproveRequest,
    username: Annotated[str, Depends(get_current_user)],
):
    try:
        result = await agent.resolve_approval(body.approval_id, body.approved)
        return _to_response(result)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=llm.friendly_error(e))


@app.get("/chat/history")
async def chat_history(
    username: Annotated[str, Depends(get_current_user)],
    limit: int = 50,
    session_id: str | None = None,
):
    """Recent turns of one session (default main) — the UI hydrates its transcript
    on load and on click-to-resume (Milestone BA)."""
    return {"messages": await memory.get_history_with_times(session_id or DEFAULT_SESSION_ID, limit)}


@app.get("/sessions")
async def sessions_list(
    username: Annotated[str, Depends(get_current_user)],
    limit: int = 20,
    q: str | None = None,
):
    """Milestone BA — the sidebar Recent list: sessions by last activity.
    Milestone BE — with q, a title/content search across all sessions."""
    if q and q.strip():
        return {"sessions": await memory.search_sessions(q.strip())}
    return {"sessions": await memory.list_sessions(limit)}


class SessionRenameBody(BaseModel):
    title: str


@app.patch("/sessions/{session_id}")
async def session_rename(
    session_id: str,
    body: SessionRenameBody,
    username: Annotated[str, Depends(get_current_user)],
):
    """Milestone BE — rename a conversation (main included)."""
    title = body.title.strip()[:100]
    if not title:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Title cannot be empty")
    if await memory.get_session_title(session_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such session")
    await memory.set_session_title(session_id, title)
    return {"id": session_id, "title": title}


@app.delete("/sessions/{session_id}")
async def session_delete(
    session_id: str,
    username: Annotated[str, Depends(get_current_user)],
):
    """Milestone BE — delete a conversation and its history. main is permanent."""
    if session_id == DEFAULT_SESSION_ID:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="The main conversation is permanent"
        )
    if not await memory.delete_session(session_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such session")
    return {"deleted": session_id}


@app.get("/skills")
async def skills_list(username: Annotated[str, Depends(get_current_user)]):
    """Milestone AW — the HUD slash-command popup lists skills alongside built-ins."""
    return {"skills": [{"name": n, "description": d} for n, d in skills.read_all()]}


_SKILL_STARTERS = {
    "study-session": "# Start a focused study session\n\nHelp me choose the next concrete assignment step, set a timer if useful, and keep distractions minimal.",
    "room-reset": "# Reset the room\n\nHelp me restore a calm room: identify a suitable saved scene, list remaining tasks, and ask before any non-scene computer action.",
    "weekly-review": "# Run a weekly review\n\nSummarize unfinished tasks, upcoming calendar events, and recent notes. Suggest the three most useful next actions.",
}


@app.get("/skills/catalog")
async def skills_catalog(username: Annotated[str, Depends(get_current_user)]):
    installed = {name for name, _ in skills.read_all()}
    return {"installed": [{"name": n, "description": d} for n, d in skills.read_all()], "starters": [{"name": name, "description": text.splitlines()[0].lstrip("# "), "installed": name in installed} for name, text in _SKILL_STARTERS.items()]}


@app.post("/skills/catalog/{name}")
async def skills_install_starter(name: str, username: Annotated[str, Depends(get_current_user)]):
    text = _SKILL_STARTERS.get(name)
    if text is None:
        raise HTTPException(status_code=404, detail="No such built-in starter skill")
    await skills.write_skill(name, text)
    return {"ok": True}


@app.get("/activity")
async def activity_list(username: Annotated[str, Depends(get_current_user)]):
    return {
        "items": await memory.list_activity_items(),
        "running_tasks": await memory.get_running_tasks(),
        "unread_count": await memory.unread_activity_count(),
    }


@app.post("/activity/read-all")
async def activity_read_all(username: Annotated[str, Depends(get_current_user)]):
    return {"updated": await memory.read_all_activity()}


@app.delete("/activity/{item_id}")
async def activity_delete(
    item_id: int, username: Annotated[str, Depends(get_current_user)]
):
    if not await memory.delete_activity_item(item_id):
        raise HTTPException(status_code=404, detail="activity item not found")
    return {"deleted": True}


@app.get("/scheduled")
async def scheduled_list(username: Annotated[str, Depends(get_current_user)]):
    """Milestone AZ — forward-looking view: upcoming reminders, recurring tasks,
    and active timers. Recurring tasks are managed via the /schedules routes;
    reminders via DELETE /reminders below; timers are read-only here."""
    return {
        "reminders": await memory.list_reminders(),
        "schedules": await memory.list_schedules(),
        "timers": timers_tool.active_timers(),
    }


@app.delete("/reminders/{reminder_id}")
async def reminder_cancel(
    reminder_id: int, username: Annotated[str, Depends(get_current_user)]
):
    if not await memory.cancel_reminder(reminder_id):
        raise HTTPException(status_code=404, detail="reminder not found")
    return {"deleted": True}


@app.get("/audit")
async def audit(
    username: Annotated[str, Depends(get_current_user)],
    limit: int = 50,
):
    """Milestone J — recent tool-call audit entries (Security log in Settings)."""
    return {"entries": await memory.get_audit_log(limit=limit)}


def _percentile(values: list[int], pct: float) -> int:
    """Nearest-rank percentile — no numpy dependency for a handful of rows."""
    if not values:
        return 0
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


@app.get("/metrics/llm")
async def metrics_llm(
    username: Annotated[str, Depends(get_current_user)],
    limit: int = 50,
):
    """Milestone AO — recent completion rows plus 24h aggregates (avg/p95 latency
    per context, tokens/day). Read-only LLM panel in Settings."""
    recent = await memory.get_recent_llm_metrics(limit=limit)
    cutoff = (datetime.now() - timedelta(hours=24)).isoformat()
    window = await memory.get_llm_metrics_since(cutoff)

    by_context: dict[str, dict] = {}
    prompt_tokens = completion_tokens = 0
    for r in window:
        c = by_context.setdefault(r["context"], {"latencies": [], "calls": 0, "retries": 0})
        c["latencies"].append(r["latency_ms"])
        c["calls"] += 1
        c["retries"] += r["retried"]
        prompt_tokens += r["prompt_tokens"] or 0
        completion_tokens += r["completion_tokens"] or 0

    contexts = {
        name: {
            "calls": c["calls"],
            "retries": c["retries"],
            "avg_latency_ms": round(sum(c["latencies"]) / len(c["latencies"])),
            "p95_latency_ms": _percentile(c["latencies"], 95),
        }
        for name, c in by_context.items()
    }
    return {
        "recent": recent,
        "window_hours": 24,
        "contexts": contexts,
        "tokens": {
            "prompt": prompt_tokens,
            "completion": completion_tokens,
            "total": prompt_tokens + completion_tokens,
        },
    }


@app.post("/hooks/{name}", status_code=status.HTTP_202_ACCEPTED)
@limiter.limit("60/minute")
async def fire_hook(
    name: str,
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
):
    """Milestone AL — external webhook ingress. The ONLY non-JWT route besides
    /health and /auth/login: authenticated by the hook's own bearer token, not
    the app JWT. A missing/disabled hook 404s; a bad token 401s and is audited.
    On success the hook runs in the background (heartbeat-style contained loop)
    and this returns immediately — the caller never blocks on the LLM turn."""
    hook = await memory.get_webhook_by_name(name)
    if hook is None or not hook["enabled"]:
        raise HTTPException(status_code=404, detail="no such webhook")
    token = ""
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    if not token or not webhooks.token_matches(token, hook["token_hash"]):
        await memory.log_tool_call("webhook", "webhook", name, status="rejected")
        raise HTTPException(status_code=401, detail="invalid webhook token")
    body = (await request.body()).decode("utf-8", errors="replace")
    await memory.log_tool_call("webhook", "webhook", name, status="ran")
    webhooks.fire(name, hook["prompt_template"], body)
    return {"status": "accepted"}


@app.post("/voice/transcribe")
@limiter.limit("30/minute")
async def voice_transcribe(
    request: Request,
    file: UploadFile,
    username: Annotated[str, Depends(get_current_user)],
):
    try:
        text = await voice.transcribe(await file.read())
        return {"text": text}
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@app.post("/voice/speak")
@limiter.limit("30/minute")
async def voice_speak(
    request: Request,
    body: SpeakRequest,
    username: Annotated[str, Depends(get_current_user)],
):
    try:
        audio = await voice.synthesize(body.text)
        return Response(content=audio, media_type="audio/wav")
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@app.post("/voice/stop")
async def voice_stop(username: Annotated[str, Depends(get_current_user)]):
    """Stop the local PC's active spoken response, if one is playing."""
    return {"stopped": local_voice.request_stop()}




# --- Static frontend (Milestone C) -------------------------------------------
# FastAPI serves the Next.js static export so one `tailscale serve --bg 8000`
# exposes frontend + API + /device as a single origin — the backend keeps its
# localhost-only bind and tailscale serve is the only ingress. Same frozen-path
# fallback as config.py. Registered last, so every API route above wins.
if getattr(sys, "frozen", False):
    # electron-builder packages the static export beside the exe (resourcesPath/out);
    # in the desktop app Electron also serves it, so this is a machine-independent
    # fallback rather than a hardcoded dev path.
    _FRONTEND_OUT = Path(sys.executable).parent / "out"
else:
    _FRONTEND_OUT = Path(__file__).resolve().parent.parent / "frontend" / "out"


@app.get("/{path:path}")
async def frontend_static(path: str):
    """Mirrors desktop/main.js's resolver: exact file, then path + ".html"
    (the export emits login.html, setup.html, ...), then 404.html."""
    out_dir = _FRONTEND_OUT.resolve()
    target = (out_dir / (path or "index.html")).resolve()
    if not target.is_relative_to(out_dir):  # traversal attempt
        target = None
    elif not target.is_file():
        with_html = target.parent / (target.name + ".html")
        target = with_html if with_html.is_file() else None
    if target is None:
        not_found = out_dir / "404.html"
        if not_found.is_file():
            return FileResponse(not_found, status_code=404)
        raise HTTPException(status_code=404)  # out/ missing (fresh checkout)
    return FileResponse(target)
