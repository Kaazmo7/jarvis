"""Gmail and primary Google Calendar for Jarvis Lite."""
import asyncio
import hashlib
import json
import re
import secrets
import webbrowser
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError

from . import google_api
from .actions import CalendarDraft, MailDraft, install_actions
from .oauth import (
    Authorization, ClientConfig, ConnectorError, ExpiredGrant, REVOKE_URL, SCOPES,
    WorkspaceVault, credential_text, token_request,
)


CALENDAR_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
GMAIL_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
RESULT_LIMIT = 10


class MentionSearch(BaseModel):
    query: str = Field(max_length=120)


def as_text(value: object, limit: int = 1024) -> str:
    return value[:limit] if isinstance(value, str) else ""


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


EVENT_FIELDS = (
    "id,etag,summary,description,start,end,location,status,organizer(self),"
    "locked,eventType,recurrence,recurringEventId,attendees(responseStatus),attendeesOmitted"
)


def event_view(item: dict) -> dict | None:
    start, end = item.get("start"), item.get("end")
    if not isinstance(start, dict) or not isinstance(end, dict) or item.get("status") == "cancelled":
        return None
    description = as_text(item.get("description"), 12_001)
    title = as_text(item.get("summary")) or "Untitled event"
    location = as_text(item.get("location"))
    return {
        "id": as_text(item.get("id")),
        "etag": as_text(item.get("etag")),
        "title": title,
        "description": description[:12_000],
        "start": as_text(start.get("dateTime") or start.get("date")),
        "end": as_text(end.get("dateTime") or end.get("date")),
        "all_day": bool(start.get("date")),
        "location": location,
        "editable": len(title) <= 200 and len(location) <= 500 and len(description) <= 12_000
                    and google_api.can_edit_event(item),
    }


async def calendar_events(client: httpx.AsyncClient, token: str, query: str = "", limit: int = RESULT_LIMIT) -> list[dict]:
    params = {
        "timeMin": datetime.now(timezone.utc).isoformat(),
        "singleEvents": "true",
        "orderBy": "startTime",
        "maxResults": limit,
        "fields": f"items({EVENT_FIELDS})",
    }
    if query:
        params["q"] = query
    payload = await google_get(client, CALENDAR_URL, token, params)
    views = (event_view(item) for item in objects(payload.get("items"))[:limit])
    return [view for view in views if view is not None]


# Chat mentions. An entry's version hashes exactly what the user previewed, so
# the turn is refused if Google's copy changed between preview and send.
MENTION_LIMIT = 5


def mention_entry(source: str, item_id: str, title: str, content: str) -> dict:
    snapshot = json.dumps([source, item_id, title, content], ensure_ascii=False)
    version = hashlib.sha256(snapshot.encode("utf-8")).hexdigest()
    return {"id": item_id, "version": version, "title": title, "content": content}


def local_time(value: str) -> str:
    # Gmail dates arrive in UTC; the model should see the user's own clock.
    try:
        return datetime.fromisoformat(value).astimezone().strftime("%A, %B %d, %Y, %I:%M %p (UTC%z)")
    except ValueError:
        return value


def gmail_entry(message: dict) -> dict:
    title = message["subject"] or "No subject"
    content = (
        f"From: {message['from']}\nTo: {message['to']}\nDate: {local_time(message['date'])}\n"
        f"Subject: {title}\n\n{message['body']}"
    )
    return mention_entry("gmail", message["id"], title, content)


def calendar_entry(event: dict) -> dict:
    lines = [f"When: {event['start']} to {event['end']}" + (" (all day)" if event["all_day"] else "")]
    if event["location"]:
        lines.append(f"Where: {event['location']}")
    if event["description"]:
        lines += ["", event["description"]]
    return mention_entry("calendar", event["id"], event["title"], "\n".join(lines))


async def gmail_mentions(client: httpx.AsyncClient, token: str, query: str) -> list[dict]:
    # An empty query lists the inbox; otherwise it uses Gmail's own search syntax.
    params = {"maxResults": MENTION_LIMIT, "fields": "messages(id)"}
    params.update({"q": query} if query else {"labelIds": "INBOX"})
    payload = await google_get(client, GMAIL_URL, token, params)
    ids = [
        item.get("id") for item in objects(payload.get("messages"))[:MENTION_LIMIT]
        if isinstance(item.get("id"), str) and re.fullmatch(google_api.GMAIL_ID, item["id"])
    ]
    messages = await asyncio.gather(*(google_api.read_message(client, token, message_id) for message_id in ids))
    return [gmail_entry(message) for message in messages]


async def calendar_mentions(client: httpx.AsyncClient, token: str, query: str) -> list[dict]:
    return [calendar_entry(event) for event in await calendar_events(client, token, query, MENTION_LIMIT)]


async def gmail_mention(client: httpx.AsyncClient, token: str, item_id: str) -> dict | None:
    if not re.fullmatch(google_api.GMAIL_ID, item_id):
        return None
    try:
        return gmail_entry(await google_api.read_message(client, token, item_id))
    except ConnectorError as error:
        if error.status == 404:
            return None
        raise


async def calendar_mention(client: httpx.AsyncClient, token: str, item_id: str) -> dict | None:
    if not re.fullmatch(google_api.EVENT_ID, item_id):
        return None
    item = await google_get(client, f"{CALENDAR_URL}/{item_id}", token, {"fields": EVENT_FIELDS}, missing_ok=True)
    event = event_view(item) if item else None
    return calendar_entry(event) if event else None


MENTION_SOURCES = {
    "gmail": (gmail_mentions, gmail_mention),
    "calendar": (calendar_mentions, calendar_mention),
}


# Read-only tools the chat model may call by itself while this plugin is enabled
# and connected. Nothing here can send mail or change the calendar.
TOOL_BODY_LIMIT = 4000
CHAT_TOOLS = {
    "search_gmail": ("gmail", "Gmail", {
        "description": (
            "Search the user's Gmail and return up to 5 matching messages with sender, date, subject and body. "
            "Use Gmail search syntax (for example from:alice newer_than:7d). An empty query returns the newest inbox messages."
        ),
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    }),
    "search_calendar": ("calendar", "Calendar", {
        "description": (
            "Search upcoming events on the user's primary Google Calendar and return up to 5, soonest first. "
            "An empty query returns the next upcoming events."
        ),
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    }),
}

# Drafting tools only stage a write; the user confirms it in the review dialog.
DRAFT_TOOLS = {
    "draft_email": ("mail", MailDraft, {
        "description": (
            "Prepare an email for the user to review and send. This does NOT send it: the user sees the exact "
            "draft and must confirm. To reply, pass reply_to_id from search_gmail and keep the original sender "
            "as 'to' and the subject as 'Re: <original subject>'."
        ),
        "parameters": {"type": "object", "properties": {
            "to": {"type": "string", "description": "One recipient email address."},
            "subject": {"type": "string"},
            "body": {"type": "string", "description": "Plain-text message body."},
            "reply_to_id": {"type": "string", "description": "Optional Gmail message id being replied to."},
        }, "required": ["to", "subject", "body"]},
    }),
    "draft_calendar_event": ("calendar", CalendarDraft, {
        "description": (
            "Prepare a new event on the user's primary Google Calendar for the user to review and save. This does "
            "NOT create it until the user confirms. Timed events use ISO 8601 with a UTC offset, for example "
            "2026-11-21T15:00:00-05:00. All-day events use YYYY-MM-DD with an exclusive end date."
        ),
        "parameters": {"type": "object", "properties": {
            "title": {"type": "string"},
            "start": {"type": "string"},
            "end": {"type": "string"},
            "all_day": {"type": "boolean"},
            "location": {"type": "string"},
            "description": {"type": "string"},
        }, "required": ["title", "start", "end"]},
    }),
}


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
        return {"id": message_id, "subject": names.get("subject") or "No subject", "from": names.get("from", ""), "date": date}

    ids = [item.get("id") for item in objects(payload.get("messages"))[:RESULT_LIMIT]]
    messages = await asyncio.gather(*(
        get_headers(message_id) for message_id in ids
        if isinstance(message_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", message_id)
    ))
    return [message for message in messages if message is not None]


class WorkspaceConnector:
    def __init__(self, home: Path, is_enabled: Callable[[], bool], transport: httpx.AsyncBaseTransport | None, config: ClientConfig | None):
        self.config = config
        self.vault = WorkspaceVault(home, config.client_id) if config else None
        self.is_enabled = is_enabled
        self.transport = transport
        self.lock = asyncio.Lock()
        self.connection_nonce = secrets.token_hex(16)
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

    async def stored_token(self) -> str | None:
        if self.vault is None:
            return None
        try:
            return await asyncio.to_thread(self.vault.refresh_token)
        except Exception:
            raise ConnectorError(503, "Jarvis Lite could not access the system credential store.") from None

    def status(self, connected: bool) -> dict:
        configured = self.config is not None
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
            return self.status(bool(await self.stored_token()))

    async def start(self) -> dict:
        async with self.lock:
            self.require_enabled()
            if self.config is None:
                raise ConnectorError(409, "Google sign-in is unavailable in this build of Jarvis Lite.")
            token = await self.stored_token()
            if token or self.pending:
                return self.status(bool(token))
            flow = Authorization(self.config)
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
            return self.status(False)

    async def finish(self, flow: Authorization) -> None:
        error = None
        try:
            async with self.http() as client:
                token = await flow.exchange(client, self.is_enabled)
            async with self.lock:
                if self.pending is not flow:
                    return
                self.require_enabled()
                if await self.stored_token():
                    raise ConnectorError(409, "Google connection changed in another window. Refresh and try again.")
                try:
                    await asyncio.to_thread(self.vault.save_refresh_token, token)
                except Exception:
                    raise ConnectorError(503, "Google authorized access, but Jarvis Lite could not store the connection.") from None
                self.connection_nonce = secrets.token_hex(16)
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
            token = await self.stored_token()
            self.error = None
            self.connection_nonce = secrets.token_hex(16)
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
            return self.status(False)

    def grant_key(self, token: str) -> str:
        return hashlib.sha256(f"{self.connection_nonce}\n{token}".encode("utf-8")).hexdigest()

    async def connected_token(self) -> str:
        self.require_enabled()
        token = await self.stored_token()
        if not token:
            raise ConnectorError(409, "Connect Google Workspace first.")
        return token

    async def connection_key(self) -> str:
        async with self.lock:
            return self.grant_key(await self.connected_token())

    async def data(self, load, *, expected_connection: str | None = None):
        async with self.lock:
            token = await self.connected_token()
            if expected_connection is not None and not secrets.compare_digest(expected_connection, self.grant_key(token)):
                raise ConnectorError(409, "Your Google connection changed. Review the action again.")
            async with self.http() as client:
                try:
                    renewed = await token_request(client, self.config, {"grant_type": "refresh_token", "refresh_token": token})
                except ExpiredGrant as error:
                    # Another Jarvis process can reconnect while this request is in flight.
                    self.error = str(error)
                    raise
                access_token = renewed.get("access_token")
                scope = renewed.get("scope")
                if not credential_text(access_token, maximum=4096) or (
                    scope is not None and (not isinstance(scope, str) or set(scope.split()) != SCOPES)
                ):
                    raise ConnectorError(502, "Google returned an invalid authorization. Connect again.")
                self.require_enabled()
                self.error = None
                return await load(client, access_token)


def create_router(home: Path, is_enabled: Callable[[], bool], *, config: ClientConfig | None = None, transport: httpx.AsyncBaseTransport | None = None) -> APIRouter:
    connector = WorkspaceConnector(home, is_enabled, transport, config)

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

    @router.post("/mentions/{source}/search")
    async def search_mentions(source: str, search: MentionSearch):
        if source not in MENTION_SOURCES:
            raise HTTPException(404, "Unknown mention.")
        find = MENTION_SOURCES[source][0]
        return {"entries": await reply(connector.data(lambda client, token: find(client, token, search.query.strip())))}

    async def approved(source: str, item_id: str, version: str) -> dict | None:
        """Refetch an attached item for one chat turn; None if it no longer matches the preview."""
        fetch = MENTION_SOURCES[source][1]
        entry = await connector.data(lambda client, token: fetch(client, token, item_id))
        return entry if entry and secrets.compare_digest(entry["version"], version) else None

    async def chat_tools() -> dict:
        """Tool name -> (schema, runner), offered only while enabled and connected."""
        try:
            if not is_enabled() or not (await connector.connection())["connected"]:
                return {}
        except ConnectorError:
            return {}

        def runner(source: str, label: str):
            async def run(arguments: dict) -> tuple[str, str, None]:
                query = arguments.get("query") if isinstance(arguments.get("query"), str) else ""
                find = MENTION_SOURCES[source][0]
                entries = await connector.data(lambda client, token: find(client, token, query.strip()[:120]))
                items = [
                    {"id": entry["id"], "title": entry["title"], "content": entry["content"][:TOOL_BODY_LIMIT]}
                    for entry in entries
                ]
                noun = "email" if source == "gmail" else "event"
                return json.dumps(items, ensure_ascii=False), f"{label} ({len(items)} {noun}{'' if len(items) == 1 else 's'})", None
            return run

        def drafter(kind: str, model):
            async def run(arguments: dict) -> tuple[str, None, dict | None]:
                try:
                    draft = model(**arguments) if kind == "mail" else model(operation="create", **arguments)
                except (TypeError, ValidationError) as error:
                    return json.dumps({"error": f"Invalid draft: {error}"}), None, None
                response = await previews[kind](draft)
                # The confirmation token goes to the local UI only, never back to the model.
                proposal = {"plugin": "google-workspace", **response}
                note = (
                    "Draft prepared and shown to the user for review. It has NOT been sent or saved; "
                    "the user must confirm it in the review dialog."
                )
                return json.dumps({"status": "awaiting_user_review", "preview": response["preview"], "note": note},
                                  ensure_ascii=False), None, proposal
            return run

        tools = {
            name: ({"type": "function", "function": {"name": name, **schema}}, runner(source, label))
            for name, (source, label, schema) in CHAT_TOOLS.items()
        }
        for name, (kind, model, schema) in DRAFT_TOOLS.items():
            tools[name] = ({"type": "function", "function": {"name": name, **schema}}, drafter(kind, model))
        return tools

    # lite.server resolves chat attachments and model tools through these hooks.
    router.context_sources = {source: approved for source in MENTION_SOURCES}
    router.chat_tools = chat_tools
    previews = install_actions(router, connector)
    router.computer_mail = previews["mail"]
    router.computer_confirm = previews["confirm"]
    return router
