from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, UploadFile, status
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
from auth import get_current_user, router as auth_router
from config import Settings, get_settings

limiter = Limiter(key_func=get_remote_address)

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


def _to_response(result: agent.ChatResult) -> ChatResponse:
    if result.approval:
        return ChatResponse(
            session_id=result.session_id,
            approval_id=result.approval.id,
            approval_description=result.approval.description,
        )
    return ChatResponse(response=result.reply or "", session_id=result.session_id)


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
