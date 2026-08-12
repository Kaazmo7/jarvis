import local_voice


def test_local_voice_status_is_read_only_snapshot():
    local_voice._set_status("muted", "set in Settings")
    snapshot = local_voice.status()
    assert snapshot == {"state": "muted", "detail": "set in Settings"}
    snapshot["state"] = "changed"
    assert local_voice.status()["state"] == "muted"
