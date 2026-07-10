import asyncio
from functools import lru_cache

from config import get_settings

from .gmail import GmailProvider


@lru_cache
def _get_provider() -> GmailProvider:
    settings = get_settings()
    return GmailProvider(settings.gmail_email, settings.gmail_app_password)


async def list_inbox(limit: int = 10) -> str:
    emails = await asyncio.to_thread(_get_provider().list_inbox, limit)
    if not emails:
        return "Inbox is empty."
    return "\n\n".join(
        f"ID: {e['id']}\nFrom: {e['from']}\nSubject: {e['subject']}\nDate: {e['date']}"
        for e in emails
    )


async def read_email(email_id: str) -> str:
    email = await asyncio.to_thread(_get_provider().read_email, email_id)
    return (
        f"From: {email['from']}\nTo: {email['to']}\nSubject: {email['subject']}\n"
        f"Date: {email['date']}\n\n{email['body']}"
    )


async def draft_email(to: str, subject: str, body: str) -> str:
    draft_id = await asyncio.to_thread(_get_provider().draft, to, subject, body)
    return f"Draft created with id {draft_id}. Call send_email with this id to actually send it."


async def send_email(draft_id: str) -> str:
    success = await asyncio.to_thread(_get_provider().send, draft_id)
    return "Email sent." if success else f"No draft found with id {draft_id}."


def describe_draft(draft_id: str) -> str | None:
    """Recipient + subject of a pending draft, for the send_email approval
    prompt (Milestone M). Never the body — same redaction reasoning as
    browser_fill's describer. None if the draft id is unknown."""
    msg = _get_provider()._drafts.get(draft_id)
    if msg is None:
        return None
    return f"to {msg['To']}, subject: {msg['Subject']}"
