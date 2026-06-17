import imaplib
import smtplib
import uuid
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser

from .base import EmailProvider


class GmailProvider(EmailProvider):
    IMAP_HOST = "imap.gmail.com"
    SMTP_HOST = "smtp.gmail.com"
    SMTP_PORT = 465

    def __init__(self, email_address: str, app_password: str):
        self.email_address = email_address
        self.app_password = app_password
        self._drafts: dict[str, EmailMessage] = {}

    def list_inbox(self, limit: int = 10) -> list[dict]:
        with imaplib.IMAP4_SSL(self.IMAP_HOST) as imap:
            imap.login(self.email_address, self.app_password)
            imap.select("INBOX", readonly=True)
            _, data = imap.search(None, "ALL")
            ids = data[0].split()[-limit:]
            emails = []
            for msg_id in reversed(ids):
                _, msg_data = imap.fetch(msg_id, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
                header = BytesParser(policy=policy.default).parsebytes(msg_data[0][1])
                emails.append({
                    "id": msg_id.decode(),
                    "from": header.get("From", ""),
                    "subject": header.get("Subject", ""),
                    "date": header.get("Date", ""),
                })
            return emails

    def read_email(self, email_id: str) -> dict:
        with imaplib.IMAP4_SSL(self.IMAP_HOST) as imap:
            imap.login(self.email_address, self.app_password)
            imap.select("INBOX", readonly=True)
            _, msg_data = imap.fetch(email_id.encode(), "(RFC822)")
            msg = BytesParser(policy=policy.default).parsebytes(msg_data[0][1])
            body_part = msg.get_body(preferencelist=("plain", "html"))
            return {
                "id": email_id,
                "from": msg.get("From", ""),
                "to": msg.get("To", ""),
                "subject": msg.get("Subject", ""),
                "date": msg.get("Date", ""),
                "body": body_part.get_content() if body_part else "",
            }

    def draft(self, to: str, subject: str, body: str) -> str:
        msg = EmailMessage()
        msg["From"] = self.email_address
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)
        draft_id = str(uuid.uuid4())
        self._drafts[draft_id] = msg
        return draft_id

    def send(self, draft_id: str) -> bool:
        msg = self._drafts.pop(draft_id, None)
        if msg is None:
            return False
        with smtplib.SMTP_SSL(self.SMTP_HOST, self.SMTP_PORT) as smtp:
            smtp.login(self.email_address, self.app_password)
            smtp.send_message(msg)
        return True
