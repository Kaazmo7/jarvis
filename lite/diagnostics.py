"""Recent problems for Settings > Copy diagnostics.

Only app facts and error messages are kept: never keys, tokens or chat text.
Home-folder paths are shortened to "~" so a pasted report doesn't name the user.
"""
import logging
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

RECENT: deque[dict] = deque(maxlen=30)


def scrub(text: str) -> str:
    return " ".join(str(text).replace(str(Path.home()), "~").split())[:400]


def record(where: str, message) -> None:
    RECENT.append({"time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                   "where": where, "message": scrub(message)})


class _Collector(logging.Handler):
    def emit(self, entry: logging.LogRecord) -> None:
        message = entry.getMessage()
        if entry.exc_info and entry.exc_info[1] is not None:
            error = entry.exc_info[1]
            message += f" ({type(error).__name__}: {error})"
        record(entry.name, message)


def install() -> None:
    """Collect warnings and errors from every lite.* logger, once per process."""
    logger = logging.getLogger("lite")
    if not any(isinstance(handler, _Collector) for handler in logger.handlers):
        logger.addHandler(_Collector(logging.WARNING))


def report(facts: dict[str, str]) -> str:
    lines = [f"Jarvis Lite diagnostics ({datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')})"]
    lines += [f"{name}: {scrub(value)}" for name, value in facts.items()]
    lines.append(f"Recent problems ({len(RECENT)}):" if RECENT else "Recent problems: none")
    lines += [f"- {item['time']} {item['where']}: {item['message']}" for item in reversed(RECENT)]
    return "\n".join(lines)
