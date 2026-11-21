"""Explicit previews and one-time confirmation for Google Workspace writes."""
import re
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime, timezone
from functools import partial
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, HTTPException, Path, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from . import google_api
from .oauth import ConnectorError

PREVIEW_LIFETIME = 600
MAX_PENDING = 64
_DATE = r"\d{4}-\d{2}-\d{2}"
_TIMESTAMP = _DATE + r"T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})"
ProviderAction = Callable[[httpx.AsyncClient, str], Awaitable[dict]]


class RequestData(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MailDraft(RequestData):
    to: str = Field(min_length=1, max_length=320)
    subject: str = Field(default="", max_length=200)
    body: str = Field(min_length=1, max_length=20_000)
    reply_to_id: str | None = Field(default=None, pattern=f"^{google_api.GMAIL_ID}$")


class CalendarDraft(RequestData):
    operation: Literal["create", "edit"]
    event_id: str | None = Field(default=None, pattern=f"^{google_api.EVENT_ID}$")
    etag: str | None = Field(default=None, pattern=f"^{google_api.ETAG}$")
    title: str = Field(min_length=1, max_length=200)
    start: str = Field(max_length=35)
    end: str = Field(max_length=35)
    all_day: StrictBool = False
    location: str = Field(default="", max_length=500)
    description: str = Field(default="", max_length=12_000)


class Confirmation(RequestData):
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


@dataclass(frozen=True)
class PendingAction:
    connection: str
    action: str
    invoke: ProviderAction
    expires_at: float


class Confirmations:
    def __init__(self):
        self.pending: dict[str, PendingAction] = {}

    def issue(self, connection: str, action: str, preview: dict, invoke: ProviderAction) -> dict:
        now = time.monotonic()
        self.pending = {token: item for token, item in self.pending.items() if item.expires_at > now}
        if len(self.pending) >= MAX_PENDING:
            raise ConnectorError(429, "Too many previews are open. Wait for some to expire and try again.")
        token = secrets.token_urlsafe(32)
        self.pending[token] = PendingAction(connection, action, invoke, now + PREVIEW_LIFETIME)
        return {"action": action, "confirmation_token": token, "expires_in": PREVIEW_LIFETIME, "preview": preview}

    def consume(self, token: str) -> PendingAction:
        item = self.pending.pop(token, None)
        if item is None or item.expires_at <= time.monotonic():
            raise ConnectorError(409, "This confirmation expired or was already used. Review the action again.")
        return item


def require_same_origin(request: Request) -> None:
    if request.headers.get("origin") != str(request.base_url).rstrip("/"):
        raise HTTPException(403, "Open the local Google Workspace panel to review or confirm an action.")


def calendar_times(start: str, end: str, all_day: bool) -> tuple[str, str]:
    try:
        pattern = _DATE if all_day else _TIMESTAMP
        if not re.fullmatch(pattern, start) or not re.fullmatch(pattern, end):
            raise ValueError
        if all_day:
            start_value, end_value = date.fromisoformat(start), date.fromisoformat(end)
        else:
            start_value = datetime.fromisoformat(start).astimezone(timezone.utc)
            end_value = datetime.fromisoformat(end).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise ConnectorError(422, "Enter valid event dates and times. Timed events need a time-zone offset.") from None
    if start_value >= end_value:
        raise ConnectorError(422, "The event must end after it starts. All-day end dates are exclusive.")
    return start_value.isoformat(), end_value.isoformat()


def install_actions(router: APIRouter, connector) -> dict:
    """Install the review/confirm routes; returns the preview builders for chat drafting."""
    confirmations = Confirmations()

    async def mail_preview(draft: MailDraft) -> dict:
        if not draft.body.strip() or any(ord(char) < 32 or ord(char) == 127 for char in draft.subject + draft.to):
            raise ConnectorError(422, "Enter a message body and a valid recipient and subject.")
        recipient = google_api.plain_address(draft.to)
        subject = draft.subject.strip()
        connection = await connector.connection_key()
        sender = await connector.data(google_api.sender_address, expected_connection=connection)
        reply = None
        if draft.reply_to_id:
            reply = await connector.data(partial(
                google_api.reply_headers, message_id=draft.reply_to_id, recipient=recipient, subject=subject,
            ), expected_connection=connection)
        payload = google_api.mail_payload(sender, recipient, subject, draft.body, reply)
        preview = {"from": sender, "to": recipient, "subject": subject, "body": draft.body, "reply_to_id": draft.reply_to_id}
        return confirmations.issue(connection, "send_mail", preview, partial(google_api.send_mail, payload=payload))

    async def calendar_preview(draft: CalendarDraft) -> dict:
        creating = draft.operation == "create"
        if creating and (draft.event_id is not None or draft.etag is not None):
            raise ConnectorError(422, "A new event cannot reference an existing event.")
        if not creating and not (draft.event_id and draft.etag):
            raise ConnectorError(422, "Choose an existing event to edit.")
        title = draft.title.strip()
        if not title:
            raise ConnectorError(422, "Enter an event title.")
        start, end = calendar_times(draft.start, draft.end, draft.all_day)
        connection = await connector.connection_key()
        current = None
        if not creating:
            current = await connector.data(partial(
                google_api.check_event_edit, event_id=draft.event_id, etag=draft.etag, all_day=draft.all_day,
            ), expected_connection=connection)
        location = draft.location.strip()
        preview = {
            "operation": draft.operation, "event_id": draft.event_id, "etag": draft.etag,
            "title": title, "start": start, "end": end, "all_day": draft.all_day,
            "location": location, "description": draft.description, "send_updates": "none",
        }
        payload = google_api.calendar_payload(title, start, end, draft.all_day, location, draft.description, creating=creating)
        if current is not None:
            payload = google_api.changed_event_fields(payload, current)
            preview["changed_fields"] = list(payload)
        return confirmations.issue(
            connection, "create_event" if creating else "edit_event", preview,
            partial(google_api.save_event, payload=payload, event_id=draft.event_id, etag=draft.etag),
        )

    @router.get("/inbox/{message_id}")
    async def inbox_message(message_id: Annotated[str, Path(pattern=f"^{google_api.GMAIL_ID}$")]):
        try:
            message = await connector.data(partial(google_api.read_message, message_id=message_id))
        except ConnectorError as error:
            raise HTTPException(error.status, str(error)) from None
        return {"message": message}

    @router.post("/mail/preview")
    async def preview_mail(draft: MailDraft, request: Request):
        require_same_origin(request)
        try:
            return await mail_preview(draft)
        except ConnectorError as error:
            raise HTTPException(error.status, str(error)) from None

    @router.post("/calendar/preview")
    async def preview_calendar(draft: CalendarDraft, request: Request):
        require_same_origin(request)
        try:
            return await calendar_preview(draft)
        except ConnectorError as error:
            raise HTTPException(error.status, str(error)) from None

    async def apply_confirmation(token: str):
        pending = confirmations.consume(token)
        result = await connector.data(pending.invoke, expected_connection=pending.connection)
        return {"action": pending.action, "result": result}

    @router.post("/actions/confirm")
    async def confirm(confirmation: Confirmation, request: Request):
        require_same_origin(request)
        try:
            return await apply_confirmation(confirmation.token)
        except ConnectorError as error:
            raise HTTPException(error.status, str(error)) from None
    return {"mail": mail_preview, "calendar": calendar_preview, "confirm": apply_confirmation}
