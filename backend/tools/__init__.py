from typing import Callable

from tools.email import draft_email, list_inbox, read_email, send_email
from tools.search import web_search

# Maps tool name → async callable.
# Add new tools here as phases are implemented.
TOOLS: dict[str, Callable] = {
    "web_search": web_search,
    "list_inbox": list_inbox,
    "read_email": read_email,
    "draft_email": draft_email,
    "send_email": send_email,
}
