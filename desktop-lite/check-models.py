"""Before a release: make sure the default and backup models still answer.

Uses the NVIDIA key Jarvis Lite saved on this PC and sends one tiny request
to each model through the app's own request code. Exits 1 if either fails.
"""
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from lite.credentials import NvidiaKeyVault  # noqa: E402
from lite.server import FALLBACK_MODEL, NVIDIA_API, provider_turn, reply_text  # noqa: E402
from lite.settings import DEFAULT_MODEL, Settings  # noqa: E402
from fastapi import HTTPException  # noqa: E402


async def check(client, key, model) -> bool:
    started = time.perf_counter()
    try:
        reply = reply_text(await provider_turn(client, key, model, [{"role": "user", "content": "Reply with just: OK"}]))
    except HTTPException as error:
        print(f"FAIL {model}: {error.detail}")
        return False
    print(f"ok   {model} ({time.perf_counter() - started:.1f}s): {reply[:40]!r}")
    return True


async def main() -> int:
    settings = Settings.from_environment()
    key = NvidiaKeyVault(settings.home).read() or settings.api_key
    if not key:
        print("No NVIDIA key is saved on this PC. Open Jarvis Lite and save one first.")
        return 1
    async with httpx.AsyncClient(base_url=NVIDIA_API + "/", timeout=httpx.Timeout(90, connect=10)) as client:
        results = [await check(client, key, model) for model in (DEFAULT_MODEL, FALLBACK_MODEL)]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
