import asyncio

import pyperclip

_MAX_READ_CHARS = 8000


def _get_clipboard() -> str:
    text = pyperclip.paste()
    if not text:
        return "The clipboard is empty."
    if len(text) > _MAX_READ_CHARS:
        return text[:_MAX_READ_CHARS] + "\n[truncated]"
    return text


def _set_clipboard(text: str) -> str:
    pyperclip.copy(text)
    return f"Copied {len(text)} characters to the clipboard."


async def get_clipboard() -> str:
    return await asyncio.to_thread(_get_clipboard)


async def set_clipboard(text: str) -> str:
    return await asyncio.to_thread(_set_clipboard, text)
