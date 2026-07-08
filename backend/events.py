"""In-process pub/sub for the /events WebSocket (Milestone A, VISION.md).

Deliberately imports nothing from the rest of the app so agent.py/main.py can
import it without cycles. Subscribers are the WebSocket objects themselves —
publish() sends directly rather than queueing per connection, so a dead socket
can't silently swallow events that were already marked delivered in the DB.
"""

import asyncio

_subscribers: set = set()

# Wake signal for main.py's _events_loop — set by notify() whenever a
# deliverable row is inserted, so pushes happen immediately instead of on the
# next timed tick.
_wake = asyncio.Event()


def reset() -> None:
    """Fresh state for a new app instance — asyncio.Event binds to the first
    loop that wait()s on it, so a re-created app (tests spin up many) must not
    reuse an Event bound to a previous, dead loop. Called from lifespan startup."""
    global _wake
    _wake = asyncio.Event()
    _subscribers.clear()


def subscribe(websocket) -> None:
    _subscribers.add(websocket)


def unsubscribe(websocket) -> None:
    _subscribers.discard(websocket)


def has_subscribers() -> bool:
    return bool(_subscribers)


def notify() -> None:
    """Signal that a deliverable row was just inserted."""
    _wake.set()


async def wait_for_work(timeout: float) -> None:
    """Block until notify() is called or timeout elapses, whichever is first."""
    try:
        await asyncio.wait_for(_wake.wait(), timeout)
    except asyncio.TimeoutError:
        pass
    _wake.clear()


async def publish(event: dict) -> None:
    """Send an event to every connected subscriber, dropping dead sockets."""
    for websocket in list(_subscribers):
        try:
            await websocket.send_json(event)
        except Exception:
            _subscribers.discard(websocket)
