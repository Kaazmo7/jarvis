import asyncio
import base64
import subprocess
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated

import numpy as np
import requests as _requests
from fastapi import Depends, FastAPI, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

import json

import agent
import events
import memory
import voice
from agent import setup_llm
from sse_starlette.sse import EventSourceResponse
from auth import get_current_user, router as auth_router, verify_token
from config import Settings, get_settings
from setup_api import router as setup_router

limiter = Limiter(key_func=get_remote_address)

# Single-user app, no conversation-list UI — one continuous session rather than
# a fresh uuid per page load (which made history/summarization meaningless).
DEFAULT_SESSION_ID = "main"

_BACKEND_DIR = Path(__file__).parent


def _radicale_ready(port: int) -> bool:
    try:
        _requests.get(f"http://127.0.0.1:{port}/", timeout=1)
        return True
    except _requests.RequestException:
        return False


async def _wait_for_radicale(port: int, timeout: float = 15.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        if await asyncio.to_thread(_radicale_ready, port):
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
                await memory.create_briefing(result.reply)
                events.notify()
        except asyncio.CancelledError:
            return
        except Exception as e:
            print(f"WARNING: briefing generation failed: {e}")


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
        await events.publish({"type": "reminder", **r})
    for r in await memory.get_due_conditional_reminders():
        if await agent.evaluate_condition(r["condition"]):
            await memory.mark_reminder_delivered(r["id"])
            await events.publish(
                {"type": "reminder", "id": r["id"], "message": r["message"], "fire_at": r["fire_at"]}
            )
        else:
            next_check = (datetime.now() + timedelta(seconds=_CONDITION_RECHECK_SECONDS)).isoformat()
            await memory.requeue_reminder(r["id"], next_check)
    for b in await memory.get_due_briefings():
        await events.publish({"type": "briefing", **b})
    for t in await memory.get_due_task_results():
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


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    setup_llm(settings)
    _warn_if_using_default_secrets(settings)
    await memory.init_db()

    # Phase 15 — self-hosted CalDAV calendar server
    app.state.radicale = None
    if settings.calendar_password:
        calendar_dir = _BACKEND_DIR / "calendar_data"
        calendar_dir.mkdir(exist_ok=True)
        htpasswd_path = calendar_dir / "htpasswd"
        if not htpasswd_path.exists():
            from passlib.apache import HtpasswdFile
            ht = HtpasswdFile(str(htpasswd_path), new=True)
            ht.set_password("jarvis", settings.calendar_password)
            ht.save()

        conf_path = _BACKEND_DIR / "radicale.conf"
        radicale_proc = subprocess.Popen(
            [sys.executable, "-m", "radicale", "--config", str(conf_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        app.state.radicale = radicale_proc
        try:
            await _wait_for_radicale(settings.calendar_port)
        except RuntimeError as e:
            print(f"WARNING: {e}")
        else:
            import caldav
            try:
                client = caldav.DAVClient(
                    url=f"http://127.0.0.1:{settings.calendar_port}",
                    username="jarvis",
                    password=settings.calendar_password,
                )
                principal = await asyncio.to_thread(client.principal)
                calendars = await asyncio.to_thread(principal.calendars)
                if not any(c.name == "Jarvis" for c in calendars):
                    await asyncio.to_thread(
                        principal.make_calendar, name="Jarvis", cal_id="jarvis"
                    )
            except Exception as e:
                print(f"WARNING: Could not ensure Jarvis calendar: {e}")

    app.state.screen_monitor = agent.start_screen_monitor()
    app.state.system_monitor = agent.start_system_monitor()
    events.reset()
    app.state.events_loop = asyncio.create_task(_events_loop())
    app.state.briefing_scheduler = (
        asyncio.create_task(_briefing_loop()) if settings.briefing_enabled else None
    )

    yield

    monitors = [app.state.screen_monitor, app.state.system_monitor, app.state.events_loop]
    if app.state.briefing_scheduler is not None:
        monitors.append(app.state.briefing_scheduler)
    for monitor in monitors:
        monitor.cancel()
        try:
            await monitor
        except asyncio.CancelledError:
            pass

    if app.state.radicale is not None:
        app.state.radicale.terminate()
        app.state.radicale.wait()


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
    images: list[str] = []  # base64 PNGs from generate_image


def _to_response(result: agent.ChatResult) -> ChatResponse:
    if result.approval:
        return ChatResponse(
            session_id=result.session_id,
            approval_id=result.approval.id,
            approval_description=result.approval.description,
            tools_used=result.tools_used,
        )
    return ChatResponse(
        response=result.reply or "", session_id=result.session_id,
        tools_used=result.tools_used, images=result.images,
    )


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/me")
async def me(username: Annotated[str, Depends(get_current_user)]):
    return {"username": username}


@app.websocket("/events")
async def events_ws(websocket: WebSocket):
    """Milestone A — unified outbound event channel. Replaces the old
    /reminders/due, /briefings/due, and /task-results/due polling endpoints."""
    settings = get_settings()
    token = websocket.query_params.get("token")
    if not token:
        await websocket.close(code=1008)
        return
    try:
        verify_token(token, settings)
    except HTTPException:
        await websocket.close(code=1008)
        return

    await websocket.accept()
    events.subscribe(websocket)
    events.notify()  # flush any backlog that accumulated while nobody was connected
    try:
        # Clients never send — this blocks until disconnect.
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        events.unsubscribe(websocket)


@app.post("/chat", response_model=ChatResponse)
@limiter.limit("30/minute")
async def chat(
    request: Request,
    body: ChatRequest,
    username: Annotated[str, Depends(get_current_user)],
):
    session_id = body.session_id or DEFAULT_SESSION_ID
    try:
        result = await agent.chat(body.message, session_id)
        return _to_response(result)
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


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
    try:
        image_b64 = base64.b64encode(await image.read()).decode("ascii")
        result = await agent.chat(message, sid, image_b64=image_b64)
        return _to_response(result)
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@app.post("/chat/stream")
@limiter.limit("30/minute")
async def chat_stream(
    request: Request,
    body: ChatRequest,
    username: Annotated[str, Depends(get_current_user)],
):
    session_id = body.session_id or DEFAULT_SESSION_ID

    async def generate():
        try:
            async for event in agent.stream_chat(body.message, session_id):
                yield {"data": json.dumps(event)}
        except Exception as e:
            yield {"data": json.dumps({"type": "error", "message": str(e), "session_id": session_id})}

    return EventSourceResponse(generate())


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
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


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


@app.websocket("/voice/listen")
async def voice_listen(websocket: WebSocket):
    settings = get_settings()
    token = websocket.query_params.get("token")
    if not token:
        await websocket.close(code=1008)
        return
    try:
        verify_token(token, settings)
    except HTTPException:
        await websocket.close(code=1008)
        return

    await websocket.accept()
    state = "listening"
    command_buffer = bytearray()
    silence_frames = 0
    command_frames = 0
    await websocket.send_json({"type": "state", "value": "listening"})

    try:
        while True:
            chunk = await websocket.receive_bytes()
            samples = np.frombuffer(chunk, dtype=np.int16)
            if len(samples) == 0:
                continue

            if state == "listening":
                if voice.predict_wakeword(samples) > settings.wakeword_threshold:
                    state = "awake"
                    command_buffer = bytearray()
                    silence_frames = 0
                    command_frames = 0
                    await websocket.send_json({"type": "state", "value": "awake"})
            else:
                command_buffer += chunk
                command_frames += 1
                rms = float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))
                silence_frames = silence_frames + 1 if rms < settings.silence_rms_threshold else 0

                if silence_frames >= settings.silence_frames_to_stop or command_frames >= settings.max_command_frames:
                    await websocket.send_json({"type": "state", "value": "processing"})
                    text = await voice.transcribe_pcm(bytes(command_buffer))
                    if text.strip():
                        await websocket.send_json({"type": "transcript", "text": text})
                    voice.reset_wakeword()
                    state = "listening"
                    await websocket.send_json({"type": "state", "value": "listening"})
    except WebSocketDisconnect:
        pass
