from abc import ABC, abstractmethod


class EmailProvider(ABC):
    @abstractmethod
    def list_inbox(self, limit: int = 10) -> list[dict]: ...

    @abstractmethod
    def read_email(self, email_id: str) -> dict: ...

    @abstractmethod
    def draft(self, to: str, subject: str, body: str) -> str: ...

    @abstractmethod
    def send(self, draft_id: str) -> bool: ...
