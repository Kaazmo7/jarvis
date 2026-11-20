"""Narrow Gmail and Calendar operations used by the Google Workspace panel."""
import base64
import binascii
import json
import re
from datetime import datetime, timezone
from email import policy
from email.errors import HeaderParseError
from email.headerregistry import Address, HeaderRegistry
from email.message import EmailMessage, Message
from html.parser import HTMLParser
from uuid import uuid4

import httpx

from .oauth import ConnectorError

GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
GMAIL_PROFILE = "https://gmail.googleapis.com/gmail/v1/users/me/profile"
CALENDAR = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
GMAIL_ID = r"[A-Za-z0-9_-]{1,128}"
EVENT_ID = r"[A-Za-z0-9_-]{1,1024}"
ETAG = r'"[!#-~]{1,256}"'
MESSAGE_ID = r"<[^<>\s@]+@[^<>\s@]+>"
MAX_BODY = 120_000
MAX_RESPONSE_BYTES = 12 * 1024 * 1024


async def google_json(client, method, url, token, *, params=None, payload=None, etag=None) -> dict:
    writing = method != "GET"
    uncertain = "Google did not confirm the change. Check Gmail Sent or Calendar before trying again."
    headers = {"Authorization": f"Bearer {token}"}
    if etag is not None:
        headers["If-Match"] = etag
    try:
        async with client.stream(method, url, params=params, json=payload, headers=headers) as response:
            status = response.status_code
            if status == 401:
                raise ConnectorError(409, "Google rejected the authorization. Connect again.")
            if status == 403:
                raise ConnectorError(403, "Google did not allow this operation. Check your account permissions.")
            if status == 404:
                raise ConnectorError(404, "This item is no longer available in Google Workspace.")
            if status == 412:
                raise ConnectorError(409, "This event changed in Google Calendar. Reload it and review the edit again.")
            if status == 429:
                raise ConnectorError(429, "Google is rate limiting requests. Try again shortly.")
            if status == 400:
                raise ConnectorError(422, "Google rejected the requested details. Edit them and review again.")
            if not response.is_success:
                raise ConnectorError(502, uncertain if writing else "Could not load this item from Google Workspace.")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise ConnectorError(502 if writing else 413, uncertain if writing else "This Google item is too large to display.")
                body.extend(chunk)
            result = json.loads(body)
            if not isinstance(result, dict):
                raise ValueError
            return result
    except (httpx.RequestError, ValueError, RecursionError):
        raise ConnectorError(502, uncertain if writing else "Could not load this item from Google Workspace.") from None


def plain_address(value: str) -> str:
    try:
        address = Address(addr_spec=value.strip())
    except (HeaderParseError, ValueError, IndexError):
        raise ConnectorError(422, "Enter one valid email address.") from None
    if not address.username or not address.domain or len(address.addr_spec) > 254:
        raise ConnectorError(422, "Enter one valid email address.")
    return address.addr_spec


def _headers(part: dict) -> dict[str, str]:
    headers = part.get("headers")
    if not isinstance(headers, list):
        return {}
    return {
        header["name"].lower(): header["value"][:4096]
        for header in headers
        if isinstance(header, dict) and isinstance(header.get("name"), str) and isinstance(header.get("value"), str)
    }


def _reply_address(headers: dict[str, str]) -> str:
    header = headers.get("reply-to") or headers.get("from") or ""
    try:
        parsed = HeaderRegistry()("To", header)
        if len(parsed.addresses) == 1 and not parsed.defects:
            return plain_address(parsed.addresses[0].addr_spec)
    except (HeaderParseError, ValueError, ConnectorError):
        pass
    return ""


class _VisibleText(HTMLParser):
    _ignored = {"head", "script", "style", "template", "noscript"}
    _blocks = {"br", "div", "p", "li", "tr", "blockquote", "h1", "h2", "h3", "pre"}

    def __init__(self):
        super().__init__()
        self.ignored: list[str] = []
        self.text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self._ignored:
            self.ignored.append(tag)
        if not self.ignored and tag in self._blocks:
            self.text.append("\n")

    def handle_endtag(self, tag):
        if self.ignored and tag == self.ignored[-1]:
            self.ignored.pop()
        if not self.ignored and tag in self._blocks:
            self.text.append("\n")

    def handle_data(self, data):
        if not self.ignored:
            self.text.append(data)


def _decode_text(part: dict, headers: dict) -> str:
    body = part.get("body")
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, str) or not data:
        return ""
    data = data[:MAX_BODY * 8]
    try:
        decoded = base64.b64decode(data + "=" * (-len(data) % 4), altchars=b"-_", validate=True)
    except (binascii.Error, ValueError):
        return ""
    mime = Message()
    mime["Content-Type"] = headers.get("content-type", "text/plain")
    try:
        return decoded.decode(mime.get_content_charset() or "utf-8", errors="replace")[:MAX_BODY]
    except LookupError:
        return decoded.decode("utf-8", errors="replace")[:MAX_BODY]


def _body_text(part: dict) -> str:
    parts = [part]
    html = ""
    while parts:
        current = parts.pop()
        mime_type = current.get("mimeType")
        headers = _headers(current)
        if current.get("filename") or headers.get("content-disposition", "").lower().startswith("attachment"):
            continue
        if isinstance(mime_type, str) and mime_type.startswith("multipart/"):
            children = current.get("parts")
            if isinstance(children, list):
                parts.extend(child for child in reversed(children) if isinstance(child, dict))
        elif mime_type == "text/plain":
            text = _decode_text(current, headers)
            if text.strip():
                return text.strip()
        elif mime_type == "text/html" and not html:
            html = _decode_text(current, headers)
    if not html:
        return ""
    parser = _VisibleText()
    try:
        parser.feed(html)
        parser.close()
    except AssertionError:
        # Invalid markup can leave some readable text parsed before the error.
        pass
    return re.sub(r"\n[ \t\n]+\n", "\n\n", "".join(parser.text)).strip()[:MAX_BODY]


async def _get_message(client, token, message_id, *, full: bool) -> tuple[dict, dict]:
    params = {"format": "full"} if full else [
        ("format", "metadata"),
        *(("metadataHeaders", name) for name in ("Subject", "From", "Reply-To", "Message-ID", "References")),
    ]
    message = await google_json(client, "GET", f"{GMAIL}/{message_id}", token, params=params)
    part = message.get("payload")
    if not isinstance(part, dict):
        raise ConnectorError(502, "Google did not return this message's details.")
    return message, part


async def read_message(client, token, message_id) -> dict:
    result, part = await _get_message(client, token, message_id, full=True)
    headers = _headers(part)
    date = headers.get("date", "")
    try:
        date = datetime.fromtimestamp(int(result["internalDate"]) / 1000, timezone.utc).isoformat()
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        pass
    return {
        "id": message_id, "thread_id": result.get("threadId", ""), "subject": headers.get("subject", ""),
        "from": headers.get("from", ""), "to": headers.get("to", ""), "date": date,
        "reply_to": _reply_address(headers), "body": _body_text(part),
    }


async def reply_headers(client, token, message_id, recipient, subject) -> tuple[str, str, str]:
    result, part = await _get_message(client, token, message_id, full=False)
    headers = _headers(part)
    original_subject = headers.get("subject", "").strip()
    reply_subject = original_subject if original_subject.lower().startswith("re:") else f"Re: {original_subject}".strip()
    if recipient != _reply_address(headers) or subject not in {original_subject, reply_subject}:
        raise ConnectorError(422, "Use the original recipient and reply subject to keep this message in its thread.")
    thread_id = result.get("threadId")
    parent_id = headers.get("message-id", "").strip()
    if not isinstance(thread_id, str) or not re.fullmatch(GMAIL_ID, thread_id) or not re.fullmatch(MESSAGE_ID, parent_id):
        raise ConnectorError(409, "This message does not have the headers needed for a threaded reply.")
    references = list(dict.fromkeys(re.findall(MESSAGE_ID, headers.get("references", ""))[-20:] + [parent_id]))
    return thread_id, parent_id, " ".join(references)


async def sender_address(client, token) -> str:
    profile = await google_json(client, "GET", GMAIL_PROFILE, token, params={"fields": "emailAddress"})
    address = profile.get("emailAddress")
    try:
        if not isinstance(address, str):
            raise ValueError
        return plain_address(address)
    except (ConnectorError, ValueError):
        raise ConnectorError(502, "Google did not confirm the Gmail sender address.") from None


def mail_payload(sender, recipient, subject, body, reply: tuple[str, str, str] | None) -> dict:
    message = EmailMessage(policy=policy.SMTP)
    message["From"] = sender
    message["To"] = recipient
    message["Subject"] = subject
    if reply:
        thread_id, parent_id, references = reply
        message["In-Reply-To"] = parent_id
        message["References"] = references
    message.set_content(body)
    payload = {"raw": base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")}
    if reply:
        payload["threadId"] = thread_id
    return payload


async def send_mail(client, token, payload) -> dict:
    response = await google_json(client, "POST", f"{GMAIL}/send", token, payload=payload)
    message_id = response.get("id")
    if not isinstance(message_id, str) or not message_id:
        raise ConnectorError(502, "Google did not confirm the send. Check Gmail Sent before trying again.")
    return {"id": message_id}


def can_edit_event(event: dict) -> bool:
    organizer = event.get("organizer")
    return (
        isinstance(organizer, dict) and organizer.get("self") is True
        and not event.get("locked") and event.get("eventType", "default") == "default"
        and not (event.get("recurrence") or event.get("recurringEventId") or event.get("attendees"))
        and not event.get("attendeesOmitted") and event.get("status") != "cancelled"
    )


async def check_event_edit(client, token, event_id, etag, all_day) -> dict:
    params = {
        "fields": "etag,organizer(self),locked,eventType,recurrence,recurringEventId,attendees,"
                  "attendeesOmitted,status,summary,description,location,start(date,dateTime,timeZone),end(date,dateTime,timeZone)"
    }
    event = await google_json(client, "GET", f"{CALENDAR}/{event_id}", token, params=params)
    if event.get("etag") != etag:
        raise ConnectorError(409, "This event changed in Google Calendar. Reload it and review the edit again.")
    if not can_edit_event(event):
        raise ConnectorError(422, "Only single events you organize without guests can be edited here.")
    start = event.get("start")
    originally_all_day = isinstance(start, dict) and bool(start.get("date"))
    if originally_all_day != all_day:
        raise ConnectorError(422, "Use the existing all-day or timed schedule when editing this event.")
    return event


def calendar_payload(title, start, end, all_day, location, description, *, creating: bool) -> dict:
    key = "date" if all_day else "dateTime"
    payload = {
        "summary": title, "start": {key: start}, "end": {key: end},
        "location": location, "description": description,
    }
    if creating:
        payload["id"] = uuid4().hex
    return payload


def changed_event_fields(payload: dict, current: dict) -> dict:
    changes = {
        field: payload[field] for field in ("summary", "description", "location")
        if payload[field] != (current.get(field) or "")
    }
    for field in ("start", "end"):
        proposed = payload[field]
        existing = current.get(field)
        if not isinstance(existing, dict):
            raise ConnectorError(502, "Google did not return this event’s complete schedule.")
        if "date" in proposed:
            equal = proposed["date"] == existing.get("date")
        else:
            try:
                old_time = datetime.fromisoformat(existing["dateTime"])
                equal = old_time == datetime.fromisoformat(proposed["dateTime"])
            except (KeyError, TypeError, ValueError):
                raise ConnectorError(502, "Google did not return this event’s complete schedule.") from None
        if not equal:
            changes[field] = {**proposed}
            if isinstance(existing.get("timeZone"), str):
                changes[field]["timeZone"] = existing["timeZone"]
    if not changes:
        raise ConnectorError(422, "Change at least one detail before reviewing the event.")
    return changes


async def save_event(client, token, payload, event_id, etag) -> dict:
    method, url = ("PATCH", f"{CALENDAR}/{event_id}") if event_id else ("POST", CALENDAR)
    response = await google_json(
        client, method, url, token, params={"sendUpdates": "none"}, payload=payload, etag=etag,
    )
    result_id = response.get("id")
    if not isinstance(result_id, str) or not result_id:
        raise ConnectorError(502, "Google did not confirm this event change. Check Google Calendar before trying again.")
    return {"id": result_id}
