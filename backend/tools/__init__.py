from typing import Callable

# Maps tool name → callable
# Register tools here as phases are added:
#   from tools.search import web_search
#   TOOLS["web_search"] = web_search
TOOLS: dict[str, Callable] = {}
