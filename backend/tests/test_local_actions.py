import local_actions


def test_only_known_local_apps_create_confirmation_requests():
    pending = local_actions.request("open steam")
    assert pending is not None and pending.app == "Steam"
    assert local_actions.request("open powershell") is None
    assert local_actions.request("delete my files") is None


async def test_confirm_runs_only_after_a_pending_request(monkeypatch):
    calls = []

    async def fake_open(app):
        calls.append(app)
        return f"Launched {app}"

    monkeypatch.setattr(local_actions, "open_app", fake_open)
    pending = local_actions.request("launch discord")
    assert pending is not None
    reply, updated = await local_actions.resolve("confirm", pending)
    assert reply == "Launched Discord"
    assert updated is None
    assert calls == ["Discord"]


async def test_cancel_never_runs_the_app(monkeypatch):
    async def should_not_run(_app):
        raise AssertionError("app launch should require confirm")

    monkeypatch.setattr(local_actions, "open_app", should_not_run)
    pending = local_actions.request("start spotify")
    reply, updated = await local_actions.resolve("cancel", pending)
    assert reply == "Cancelled."
    assert updated is None


async def test_safe_media_and_lock_actions_require_confirmation(monkeypatch):
    calls = []

    def fake_run(action, label):
        calls.append((action, label))
        return f"Ran {action}"

    monkeypatch.setattr(local_actions, "_run_local", fake_run)
    pending = local_actions.request("volume down")
    assert pending is not None and pending.action == "volume_down"
    reply, updated = await local_actions.resolve("confirm", pending)
    assert reply == "Ran volume_down"
    assert updated is None
    assert calls == [("volume_down", "volume down")]

    pending = local_actions.request("lock screen")
    assert pending is not None and pending.action == "lock"
