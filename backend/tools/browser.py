import asyncio
import ipaddress
import socket
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

_MAX_READ_CHARS = 8000
_TIMEOUT_SECONDS = 10


def _is_safe_url(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return False
    try:
        ip = ipaddress.ip_address(socket.gethostbyname(parsed.hostname))
    except (socket.gaierror, ValueError):
        return False
    return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved)


def _read_page(url: str) -> str:
    if not _is_safe_url(url):
        return "Refused: URL must be a public http/https address."
    try:
        resp = requests.get(url, timeout=_TIMEOUT_SECONDS, headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()
    except requests.RequestException as e:
        return f"Error fetching page: {e}"
    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    text = " ".join(soup.get_text(separator=" ").split())
    if len(text) > _MAX_READ_CHARS:
        return text[:_MAX_READ_CHARS] + "\n[truncated]"
    return text


async def read_page(url: str) -> str:
    return await asyncio.to_thread(_read_page, url)
