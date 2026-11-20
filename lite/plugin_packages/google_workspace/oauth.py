"""Google Desktop OAuth with a temporary loopback callback and OS storage."""
import asyncio
import base64
import hashlib
import os
import re
import secrets
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from ...credentials import _system_keyring


AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
SCOPES = frozenset({
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/calendar.events.owned",
})
APP_CLIENT_ID = Path(__file__).with_name("app-client-id.txt")
CALLBACK_PATH = "/"
SIGN_IN_TIMEOUT = 300


class ConnectorError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class ExpiredGrant(ConnectorError):
    def __init__(self):
        super().__init__(409, "Google sign-in expired. Disconnect and connect again.")


@dataclass(frozen=True)
class ClientConfig:
    client_id: str
    client_secret: str = field(default="", repr=False)

    @classmethod
    def from_fields(cls, client_id: object, client_secret: object = "") -> "ClientConfig":
        if (
            not credential_text(client_id, maximum=240)
            or not re.fullmatch(r"[A-Za-z0-9_-]+\.apps\.googleusercontent\.com", client_id)
            or (client_secret != "" and not credential_text(client_secret, maximum=240))
        ):
            raise ConnectorError(422, "The Jarvis Lite Google app registration is invalid.")
        return cls(client_id, client_secret)


def app_client(client_id: str = "", client_secret: str = "") -> ClientConfig | None:
    if client_id or client_secret:
        return ClientConfig.from_fields(client_id, client_secret)
    try:
        bundled = APP_CLIENT_ID.read_text(encoding="utf-8-sig").split()
    except FileNotFoundError:
        return None
    # Google's token endpoint requires a Desktop client's secret even with PKCE;
    # for installed apps it is not confidential, so builds may bundle it as line two.
    return ClientConfig.from_fields(*bundled[:2]) if bundled else None


def credential_text(value: object, *, maximum: int = 1200) -> bool:
    return isinstance(value, str) and 0 < len(value) <= maximum and all(33 <= ord(char) <= 126 for char in value)


class WorkspaceVault:
    def __init__(self, home: Path, client_id: str):
        profile = hashlib.sha256(os.fsencode(os.path.normcase(home.resolve()))).hexdigest()
        self.service = f"jarvis-lite/{profile}/google-workspace"
        grant = " ".join([client_id, *sorted(SCOPES)])
        # Keep tokens tied to the registration and permissions that issued them.
        self.key = "refresh-" + hashlib.sha256(grant.encode("ascii")).hexdigest()[:24]

    def refresh_token(self) -> str | None:
        return _system_keyring().get_password(self.service, self.key)

    def save_refresh_token(self, token: str) -> None:
        _system_keyring().set_password(self.service, self.key, token)

    def clear_refresh_token(self) -> None:
        _system_keyring().delete_password(self.service, self.key)


class Authorization:
    def __init__(self, config: ClientConfig):
        self.config = config
        self._state = secrets.token_urlsafe(32)
        self._verifier = secrets.token_urlsafe(64)
        self.code = asyncio.get_running_loop().create_future()
        self.server: asyncio.Server | None = None
        self.redirect_uri = ""
        self.task: asyncio.Task | None = None

    async def start(self) -> bool:
        # Reserve the actual callback socket before launching the browser.
        self.server = await asyncio.start_server(self._handle_callback, "127.0.0.1", 0, limit=8192)
        port = self.server.sockets[0].getsockname()[1]
        self.redirect_uri = f"http://127.0.0.1:{port}"
        challenge = base64.urlsafe_b64encode(hashlib.sha256(self._verifier.encode("ascii")).digest()).decode().rstrip("=")
        params = {
            "client_id": self.config.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": " ".join(sorted(SCOPES)),
            "state": self._state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "access_type": "offline",
            "prompt": "consent select_account",
        }
        return await asyncio.wait_for(asyncio.to_thread(webbrowser.open, AUTH_URL + "?" + urlencode(params), 1), 10)

    async def close(self) -> None:
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()

    async def _handle_callback(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 3)
            request, *headers = raw.decode("ascii").split("\r\n")
            method, path, _ = request.split(" ")
            parsed = urlsplit(path)
            host = f"host: {urlsplit(self.redirect_uri).netloc}"
            params = parse_qs(parsed.query, strict_parsing=True, max_num_fields=16)
            states = params.get("state")
            valid = (
                method == "GET" and parsed.path == CALLBACK_PATH and host in [line.lower() for line in headers]
                and states is not None and len(states) == 1
                and secrets.compare_digest(states[0].encode(), self._state.encode()) and not self.code.done()
            )
            if not valid:
                await self._respond(writer, "400 Bad Request", "This Google sign-in request is invalid or expired.")
                return
            codes = params.get("code", [])
            code = codes[0] if len(codes) == 1 and "error" not in params and credential_text(codes[0], maximum=4000) else None
            self.code.set_result(code)
            await self._respond(writer, "200 OK", "Return to Jarvis Lite to finish Google sign-in.")
        except (OSError, TimeoutError, UnicodeError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

    @staticmethod
    async def _respond(writer: asyncio.StreamWriter, status: str, message: str) -> None:
        body = ("<!doctype html><meta charset=utf-8><title>Jarvis Lite</title><p>" + message + "</p>").encode()
        headers = (
            f"HTTP/1.1 {status}\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {len(body)}\r\n"
            "Cache-Control: no-store\r\nReferrer-Policy: no-referrer\r\nContent-Security-Policy: default-src 'none'\r\nConnection: close\r\n\r\n"
        )
        writer.write(headers.encode() + body)
        await writer.drain()

    async def exchange(self, client: httpx.AsyncClient, is_enabled: Callable[[], bool]) -> str:
        code = await asyncio.wait_for(self.code, SIGN_IN_TIMEOUT)
        if code is None:
            raise ConnectorError(409, "Google sign-in was canceled or access was declined.")
        if not is_enabled():
            raise ConnectorError(409, "Google Workspace was disabled. Enable it before connecting again.")
        result = await token_request(client, self.config, {
            "grant_type": "authorization_code", "code": code,
            "redirect_uri": self.redirect_uri, "code_verifier": self._verifier,
        })
        scope = result.get("scope")
        if not isinstance(scope, str) or set(scope.split()) != SCOPES:
            raise ConnectorError(409, "Allow the requested Gmail and Calendar permissions to connect Google Workspace.")
        refresh_token = result.get("refresh_token")
        if not credential_text(refresh_token):
            raise ConnectorError(502, "Google did not return a usable refresh token. Connect again.")
        return refresh_token


async def token_request(client: httpx.AsyncClient, config: ClientConfig, fields: dict[str, str]) -> dict:
    data = {**fields, "client_id": config.client_id}
    if config.client_secret:
        data["client_secret"] = config.client_secret
    try:
        response = await client.post(TOKEN_URL, data=data)
        result = response.json()
    except (httpx.RequestError, ValueError):
        raise ConnectorError(502, "Could not complete Google authorization. Try again.") from None
    if isinstance(result, dict):
        if result.get("error") == "invalid_grant":
            raise ExpiredGrant()
        if response.is_success:
            return result
    raise ConnectorError(502, "Google declined the authorization request. Check the Desktop client setup and try again.")
