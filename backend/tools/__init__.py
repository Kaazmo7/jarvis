from typing import Callable

from tools.computer import list_dir, open_app, read_file, run_code, run_shell, screenshot, write_file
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
    "run_code": run_code,
    "run_shell": run_shell,
    "read_file": read_file,
    "write_file": write_file,
    "list_dir": list_dir,
    "open_app": open_app,
    "screenshot": screenshot,
}
