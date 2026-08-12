import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated

import pyotp
from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jose import JWTError, jwt
from pydantic import BaseModel

from config import Settings, get_settings
from ratelimit import came_via_tunnel, limiter

router = APIRouter(prefix="/auth", tags=["auth"])
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


def _create_token(username: str, expires_delta: timedelta, settings: Settings) -> str:
    payload = {
        "sub": username,
        "exp": datetime.now(timezone.utc) + expires_delta,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_access_token(settings: Settings) -> str:
    return _create_token(
        settings.jarvis_username,
        timedelta(minutes=settings.access_token_expire_minutes),
        settings,
    )


def remote_bootstrap_blocked(headers, settings: Settings) -> bool:
    """Whether a fresh install is being accessed through the public tunnel.

    This has to protect token verification as well as the login endpoint: the
    default JWT secret is public, so blocking only a password login would still
    let an attacker forge a bearer token.
    """
    return came_via_tunnel(headers) and (
        settings.jarvis_password == Settings.model_fields["jarvis_password"].default
        or settings.jwt_secret == Settings.model_fields["jwt_secret"].default
    )


def decode_token(token: str, settings: Settings) -> dict:
    """Decode and validate a JWT (signature + expiry), returning the payload.
    Raises 401 on any JWT error — the single decode path for both HTTP user
    tokens and Milestone F device tokens."""
    exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except JWTError:
        raise exc


def verify_token(token: str, settings: Settings) -> str:
    payload = decode_token(token, settings)
    username: str | None = payload.get("sub")
    if username is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return username


# Milestone F — a long-lived, revocable device token for headless voice
# satellites. The jti is stored in memory.device_tokens; deleting that row
# revokes the token (checked on the /device socket). Signed with the same
# jwt_secret, so rotating the password (which rotates the secret) invalidates
# all device tokens — re-mint after a rotation.
_DEVICE_TOKEN_YEARS = 10


def create_device_token(settings: Settings) -> tuple[str, str]:
    """Return (jti, jwt). The caller persists the jti in memory.device_tokens."""
    jti = secrets.token_hex(16)
    payload = {
        "sub": settings.jarvis_username,
        "jti": jti,
        "scope": "device",
        "exp": datetime.now(timezone.utc) + timedelta(days=365 * _DEVICE_TOKEN_YEARS),
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    return jti, token


async def get_current_user(
    request: Request,
    token: Annotated[str, Depends(oauth2_scheme)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> str:
    if remote_bootstrap_blocked(request.headers, settings):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Initial setup must be completed from the local device before remote access is allowed",
        )
    return verify_token(token, settings)


@router.post("/login", response_model=Token)
@limiter.limit("5/minute")  # the public-facing brute-force surface (Milestone C)
async def login(
    request: Request,
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    settings: Annotated[Settings, Depends(get_settings)],
    totp: Annotated[str | None, Form()] = None,
):
    # A fresh install intentionally has documented bootstrap credentials so the
    # local setup wizard is usable.  They must never be accepted through the
    # public tunnel: the default JWT secret is equally dangerous because it can
    # be used to mint a token without logging in.
    if remote_bootstrap_blocked(request.headers, settings):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Initial setup must be completed from the local device before remote login is allowed",
        )
    if (
        form_data.username != settings.jarvis_username
        or form_data.password != settings.jarvis_password
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    # Milestone J — second factor, only enforced once a secret is enrolled
    # (blank = 2FA off, so upgrading never locks the user out).
    if settings.totp_secret and not pyotp.TOTP(settings.totp_secret).verify(totp or ""):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing authenticator code",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return Token(access_token=create_access_token(settings))
