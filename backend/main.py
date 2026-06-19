import base64
from contextlib import asynccontextmanager
from typing import Annotated

import numpy as np
from fastapi import Depends, FastAPI, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

import agent
import memory
import voice
from agent import setup_llm
from auth import get_current_user, router as auth_router, verify_token
from config import Settings, get_settings

limiter = Limiter(key_func=get_remote_address)

# Phase 10 — always-listening voice tuning. Likely needs real-world adjustment
# once tested with a live mic (see HANDOFF.md).
_SILENCE_RMS_THRESHOLD = 500  # int16 RMS energy below this counts as silence
_SILENCE_FRAMES_TO_STOP = 15  # ~1.2s of silence (at 80ms/frame) ends a command
_MAX_COMMAND_FRAMES = 100  # ~8s safety cap so a stuck command can't buffer forever

# Single-user app, no conversation-list UI — one continuous session rather than
# a fresh uuid per page load (which made history/summarization meaningless).
DEFAULT_SESSION_ID = "main"


def _warn_if_using_default_secrets(settings: Settings) -> None:
    if settings.jwt_secret == Settings.model_fields["jwt_secret"].default:
        print("WARNING: JWT_SECRET is still the default — set a real one before exposing this to a network.")
    if settings.jarvis_password == Settings.model_fields["jarvis_password"].default:
        print("WARNING: JARVIS_PASSWORD is still the default — set a real one before exposing this to a network.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    setup_llm(settings)
    _warn_if_using_default_secrets(settings)
    await memory.init_db()
    yield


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


def _to_response(result: agent.ChatResult) -> ChatResponse:
    if result.approval:
        return ChatResponse(
            session_id=result.session_id,
            approval_id=result.approval.id,
            approval_description=result.approval.description,
            tools_used=result.tools_used,
        )
    return ChatResponse(response=result.reply or "", session_id=result.session_id, tools_used=result.tools_used)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/me")
async def me(username: Annotated[str, Depends(get_current_user)]):
    return {"username": username}


@app.get("/reminders/due")
@limiter.limit("30/minute")
async def reminders_due(request: Request, username: Annotated[str, Depends(get_current_user)]):
    return await memory.get_due_reminders()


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
                if voice.predict_wakeword(samples) > voice.WAKEWORD_THRESHOLD:
                    state = "awake"
                    command_buffer = bytearray()
                    silence_frames = 0
                    command_frames = 0
                    await websocket.send_json({"type": "state", "value": "awake"})
            else:
                command_buffer += chunk
                command_frames += 1
                rms = float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))
                silence_frames = silence_frames + 1 if rms < _SILENCE_RMS_THRESHOLD else 0

                if silence_frames >= _SILENCE_FRAMES_TO_STOP or command_frames >= _MAX_COMMAND_FRAMES:
                    await websocket.send_json({"type": "state", "value": "processing"})
                    text = await voice.transcribe_pcm(bytes(command_buffer))
                    if text.strip():
                        await websocket.send_json({"type": "transcript", "text": text})
                    voice.reset_wakeword()
                    state = "listening"
                    await websocket.send_json({"type": "state", "value": "listening"})
    except WebSocketDisconnect:
        pass
