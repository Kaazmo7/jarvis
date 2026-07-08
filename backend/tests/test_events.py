import pytest

import events

# The /events endpoint was replaced by /device (Milestone B) — its auth and
# delivery tests live in test_device.py now. What remains here is the
# endpoint-free unit test of events.py itself, which is unchanged.


@pytest.fixture(autouse=True)
def clear_subscribers():
    events._subscribers.clear()
    events._wake.clear()
    yield
    events._subscribers.clear()
    events._wake.clear()


async def test_publish_drops_dead_subscribers():
    class DeadSocket:
        async def send_json(self, event):
            raise RuntimeError("client went away")

    class LiveSocket:
        def __init__(self):
            self.sent = []

        async def send_json(self, event):
            self.sent.append(event)

    dead, live = DeadSocket(), LiveSocket()
    events.subscribe(dead)
    events.subscribe(live)
    await events.publish({"type": "reminder", "message": "hi"})
    assert live.sent == [{"type": "reminder", "message": "hi"}]
    assert dead not in events._subscribers
    assert live in events._subscribers
