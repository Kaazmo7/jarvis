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
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    try:
        # Resolve every address family, not just the first IPv4 record.  A
        # hostname with any private answer is unsafe: requests may select that
        # address even if gethostbyname happened to return a public one.
        addresses = {
            ipaddress.ip_address(info[4][0])
            for info in socket.getaddrinfo(parsed.hostname, None, type=socket.SOCK_STREAM)
        }
    except (socket.gaierror, ValueError, OSError):
        return False
    return bool(addresses) and all(
        not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved)
        for ip in addresses
    )


def _read_page(url: str) -> str:
    if not _is_safe_url(url):
        return "Refused: URL must be a public http/https address."
    try:
        # Do not follow redirects automatically.  Validating only the first
        # URL lets a public site bounce this server to a loopback or private
        # address; refusing redirects is safer than treating the location as
        # trusted.  Disable environment proxies too, since a configured proxy
        # can turn an otherwise public request into an internal one.
        with requests.Session() as session:
            session.trust_env = False
            resp = session.get(
                url,
                timeout=_TIMEOUT_SECONDS,
                headers={"User-Agent": "Mozilla/5.0"},
                allow_redirects=False,
            )
        if resp.is_redirect:
            return "Refused: redirects are not followed when reading pages."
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
