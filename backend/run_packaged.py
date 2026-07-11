import uvicorn

from config import get_settings
from main import app

if __name__ == "__main__":
    # localhost-only, permanently — the cloudflared tunnel is the sole ingress.
    uvicorn.run(app, host="127.0.0.1", port=get_settings().app_port)
