from typing import Callable

from tools.search import web_search

# Maps tool name → async callable.
# Add new tools here as phases are implemented.
TOOLS: dict[str, Callable] = {
    "web_search": web_search,
}
