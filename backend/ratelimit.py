from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request


def _client_ip(request: Request) -> str:
    # Behind cloudflared every request reaches uvicorn from 127.0.0.1, which
    # would collapse all rate-limit buckets into one. Cloudflare sets
    # CF-Connecting-IP to the real client on every proxied request.
    return request.headers.get("CF-Connecting-IP") or get_remote_address(request)


limiter = Limiter(key_func=_client_ip)
