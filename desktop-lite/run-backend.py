"""Private sidecar entry point used by the Windows desktop launcher."""
import errno
import socket
import sys
import threading

import uvicorn

from lite.server import app


def run() -> None:
    # Load OpenBLAS before the shutdown thread blocks on piped stdin.
    # A first NumPy import during transcription can deadlock on Windows.
    import numpy  # noqa: F401

    with socket.socket() as listener:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            listener.bind(("127.0.0.1", 8002))
        except OSError as error:
            if error.errno != errno.EADDRINUSE and getattr(error, "winerror", None) not in (10013, 10048):
                raise
            listener.bind(("127.0.0.1", 0))
        listener.listen()

        server = uvicorn.Server(uvicorn.Config(
            app,
            loop="asyncio",
            http="h11",
            ws="none",
            lifespan="on",
            proxy_headers=False,
            timeout_graceful_shutdown=3,
        ))

        def stop_when_desktop_exits() -> None:
            sys.stdin.buffer.read(1)
            server.should_exit = True

        threading.Thread(target=stop_when_desktop_exits, daemon=True).start()
        print(f"JARVIS_LITE_PORT={listener.getsockname()[1]}", flush=True)
        server.run(sockets=[listener])


if __name__ == "__main__":
    run()
