"""Read-only Gmail headers and primary Google Calendar events for Jarvis Lite."""
import asyncio
import json
import re
import webbrowser
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Request

from .oauth import (
    Authorization, ClientConfig, ConnectorError, ExpiredGrant, REVOKE_URL, SCOPES,
    WorkspaceVault, credential_text, token_request,
)


CALENDAR_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
GMAIL_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
MAX_CLIENT_FILE_BYTES = 16_384
RESULT_LIMIT = 10


def as_text(value: object) -> str:
    return value[:1024] if isinstance(value, str) else ""


def objects(value: object) -> list[dict]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


async def google_get(client: httpx.AsyncClient, url: str, token: str, params, *, missing_ok: bool = False) -> dict:
    try:
        response = await client.get(url, params=params, headers={"Authorization": f"Bearer {token}"})
        if response.status_code == 404 and missing_ok:
            return {}
        if response.status_code == 403:
            raise ConnectorError(403, "Google denied access. Check API enablement and your Google account permissions.")
        if response.status_code == 429:
            raise ConnectorError(429, "Google is rate limiting requests. Try again shortly.")
        if response.status_code == 401:
            raise ConnectorError(409, "Google rejected the authorization. Try disconnecting and connecting again.")
        if response.is_success:
            result = response.json()
            if isinstance(result, dict):
                return result
    except (httpx.RequestError, ValueError):
        pass
    raise ConnectorError(502, "Could not load Google Workspace data. Try again.")


async def calendar_events(client: httpx.AsyncClient, token: str) -> list[dict]:
    payload = await google_get(client, CALENDAR_URL, token, {
        "timeMin": datetime.now(timezone.utc).isoformat(),
        "singleEvents": "true",
        "orderBy": "startTime",
        "maxResults": RESULT_LIMIT,
        "fields": "items(summary,start,end,location,status)",
    })
    events = []
    for item in objects(payload.get("items"))[:RESULT_LIMIT]:
        start, end = item.get("start"), item.get("end")
        if not isinstance(start, dict) or not isinstance(end, dict):
            continue
        if item.get("status") != "cancelled":
            events.append({
                "title": as_text(item.get("summary")) or "Untitled event",
                "start": as_text(start.get("dateTime") or start.get("date")),
                "end": as_text(end.get("dateTime") or end.get("date")),
                "all_day": bool(start.get("date")),
                "location": as_text(item.get("location")),
            })
    return events


async def inbox_headers(client: httpx.AsyncClient, token: str) -> list[dict]:
    payload = await google_get(client, GMAIL_URL, token, {
        "labelIds": "INBOX", "maxResults": RESULT_LIMIT, "fields": "messages(id)",
    })

    async def get_headers(message_id: str) -> dict | None:
        payload = await google_get(client, f"{GMAIL_URL}/{message_id}", token, [
            ("format", "metadata"), ("metadataHeaders", "From"), ("metadataHeaders", "Subject"),
            ("metadataHeaders", "Date"), ("fields", "internalDate,payload(headers(name,value))"),
        ], missing_ok=True)
        if not payload:
            return None
        message = payload.get("payload")
        headers = message.get("headers") if isinstance(message, dict) else None
        names = {
            as_text(item.get("name")).lower(): as_text(item.get("value"))
            for item in objects(headers)
        }
        date = names.get("date", "")
        try:
            date = datetime.fromtimestamp(int(payload["internalDate"]) / 1000, timezone.utc).isoformat()
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            pass
        return {"subject": names.get("subject") or "No subject", "from": names.get("from", ""), "date": date}

    ids = [item.get("id") for item in objects(payload.get("messages"))[:RESULT_LIMIT]]
    messages = await asyncio.gather(*(
        get_headers(message_id) for message_id in ids
        if isinstance(message_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", message_id)
    ))
    return [message for message in messages if message is not None]


class WorkspaceConnector:
    def __init__(self, home: Path, is_enabled: Callable[[], bool], transport: httpx.AsyncBaseTransport | None):
        self.vault = WorkspaceVault(home)
        self.is_enabled = is_enabled
        self.transport = transport
        self.lock = asyncio.Lock()
        self.pending: Authorization | None = None
        self.error: str | None = None

    def http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=self.transport,
            timeout=httpx.Timeout(10, connect=5),
            limits=httpx.Limits(max_connections=5),
            follow_redirects=False,
        )

    def require_enabled(self) -> None:
        if not self.is_enabled():
            raise ConnectorError(409, "Enable Google Workspace in Plugins first.")

    async def stored(self) -> tuple[ClientConfig | None, str | None]:
        try:
            return await asyncio.to_thread(lambda: (self.vault.configuration(), self.vault.refresh_token()))
        except Exception:
            raise ConnectorError(503, "Jarvis Lite could not access the system credential store.") from None

    def status(self, configured: bool, connected: bool) -> dict:
        if self.pending:
            state = "connecting"
        elif self.error:
            state = "error"
        elif connected:
            state = "connected"
        else:
            state = "disconnected" if configured else "unconfigured"
        return {"configured": configured, "connected": connected, "state": state, "error": self.error}

    async def connection(self) -> dict:
        async with self.lock:
            config, token = await self.stored()
            return self.status(bool(config), bool(config and token))

    async def configure(self, config: ClientConfig) -> dict:
        async with self.lock:
            self.require_enabled()
            _, token = await self.stored()
            if self.pending or token:
                raise ConnectorError(409, "Disconnect Google Workspace before changing the Desktop client configuration.")
            try:
                await asyncio.to_thread(self.vault.save_configuration, config)
            except Exception:
                raise ConnectorError(503, "Google client configuration could not be saved to the system credential store.") from None
            self.error = None
            return self.status(True, False)

    async def start(self) -> dict:
        async with self.lock:
            self.require_enabled()
            config, token = await self.stored()
            if config is None:
                raise ConnectorError(409, "Add a Google Desktop client configuration first.")
            if token or self.pending:
                return self.status(True, bool(token))
            flow = Authorization(config)
            try:
                if not await flow.start():
                    raise OSError
            except (OSError, webbrowser.Error):
                await flow.close()
                raise ConnectorError(502, "Could not open Google sign-in in the system browser. Try again.") from None
            except asyncio.CancelledError:
                await flow.close()
                raise
            self.pending = flow
            self.error = None
            flow.task = asyncio.create_task(self.finish(flow))
            return self.status(True, False)

    async def finish(self, flow: Authorization) -> None:
        error = None
        try:
            async with self.http() as client:
                token = await flow.exchange(client, self.is_enabled)
            async with self.lock:
                if self.pending is not flow:
                    return
                self.require_enabled()
                config, stored_token = await self.stored()
                if config != flow.config or stored_token:
                    raise ConnectorError(409, "Google connection changed in another window. Refresh and try again.")
                try:
                    await asyncio.to_thread(self.vault.save_refresh_token, token)
                except Exception:
                    raise ConnectorError(503, "Google authorized access, but Jarvis Lite could not store the connection.") from None
                self.pending = None
        except ConnectorError as exc:
            error = str(exc)
        except TimeoutError:
            error = "Google sign-in timed out. Connect again."
        finally:
            await flow.close()
            async with self.lock:
                if self.pending is flow:
                    self.pending = None
                    self.error = error

    async def close(self) -> None:
        async with self.lock:
            flow = self.pending
            self.pending = None
        if flow is not None:
            await flow.close()
            if flow.task:
                flow.task.cancel()
                await asyncio.gather(flow.task, return_exceptions=True)

    async def disconnect(self) -> dict:
        async with self.lock:
            flow = self.pending
            self.pending = None
            if flow is not None:
                await flow.close()
                if flow.task:
                    flow.task.cancel()
            config, token = await self.stored()
            self.error = None
            if token:
                try:
                    await asyncio.to_thread(self.vault.clear_refresh_token)
                except Exception:
                    raise ConnectorError(503, "Jarvis Lite could not remove the Google credential from the system store.") from None
                try:
                    async with self.http() as client:
                        response = await client.post(REVOKE_URL, data={"token": token})
                        response.raise_for_status()
                except httpx.HTTPError:
                    self.error = "Disconnected on this device. Remove Google access in your Google Account if needed."
            return self.status(bool(config), False)

    async def data(self, load):
        async with self.lock:
            self.require_enabled()
            config, token = await self.stored()
            if config is None or token is None:
                raise ConnectorError(409, "Connect Google Workspace first.")
            async with self.http() as client:
                try:
                    renewed = await token_request(client, config, {"grant_type": "refresh_token", "refresh_token": token})
                except ExpiredGrant:
                    try:
                        await asyncio.to_thread(self.vault.clear_refresh_token)
                    except Exception:
                        pass
                    raise
                access_token = renewed.get("access_token")
                scope = renewed.get("scope")
                if not credential_text(access_token, maximum=4096) or (
                    scope is not None and (not isinstance(scope, str) or set(scope.split()) != SCOPES)
                ):
                    raise ConnectorError(502, "Google returned an invalid authorization. Connect again.")
                return await load(client, access_token)


def create_router(home: Path, is_enabled: Callable[[], bool], *, transport: httpx.AsyncBaseTransport | None = None) -> APIRouter:
    connector = WorkspaceConnector(home, is_enabled, transport)

    @asynccontextmanager
    async def lifespan(_app):
        try:
            yield
        finally:
            await connector.close()

    router = APIRouter(prefix="/api/plugins/google-workspace", lifespan=lifespan)

    async def reply(operation):
        try:
            return await operation
        except ConnectorError as error:
            raise HTTPException(error.status, str(error)) from None

    @router.get("/connection")
    async def connection():
        return await reply(connector.connection())

    @router.put("/configuration")
    async def configuration(request: Request):
        if request.headers.get("origin") != str(request.base_url).rstrip("/"):
            raise HTTPException(403, "Open the local Google Workspace panel to save configuration.")
        if request.headers.get("content-type", "").partition(";")[0].lower().strip() != "application/json":
            raise HTTPException(415, "Select the downloaded Google Desktop client JSON file.")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_CLIENT_FILE_BYTES:
                raise HTTPException(413, "The Google Desktop client JSON is too large.")
            body.extend(chunk)
        try:
            config = ClientConfig.from_download(json.loads(body))
        except (ValueError, RecursionError, ConnectorError):
            raise HTTPException(422, "Select a valid Google Desktop OAuth client JSON file.") from None
        return await reply(connector.configure(config))

    @router.post("/connect")
    async def connect():
        return await reply(connector.start())

    @router.post("/disconnect")
    async def disconnect():
        return await reply(connector.disconnect())

    @router.get("/calendar")
    async def calendar():
        return {"events": await reply(connector.data(calendar_events))}

    @router.get("/inbox")
    async def inbox():
        return {"messages": await reply(connector.data(inbox_headers))}

    return router
