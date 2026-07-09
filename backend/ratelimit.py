from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request


def _client_ip(request: Request) -> str:
    # Behind cloudflared every request reaches uvicorn from 127.0.0.1, which
    # would collapse all rate-limit buckets into one. Cloudflare sets
    # CF-Connecting-IP to the real client on every proxied request.
    return request.headers.get("CF-Connecting-IP") or get_remote_address(request)


def came_via_tunnel(headers) -> bool:
    # The backend binds localhost-only and cloudflared is the sole public
    # ingress, which sets CF-Connecting-IP on every proxied request. So the
    # header's presence means the request came from off-machine through the
    # public tunnel (remote); its absence means a direct localhost connection
    # (the desktop app / next dev — trusted). Works for HTTP requests and
    # WebSocket handshakes alike (both expose case-insensitive .headers).
    return "cf-connecting-ip" in headers


limiter = Limiter(key_func=_client_ip)
