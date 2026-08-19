from voice import is_stop_command_text


def test_accepts_only_standalone_stop_commands():
    assert is_stop_command_text("Stop")
    assert is_stop_command_text("cancel!")
    assert is_stop_command_text("Stop, Jarvis.")
    assert is_stop_command_text("cancel jarvis")


def test_rejects_normal_speech_that_mentions_stop():
    assert not is_stop_command_text("Jarvis, stop the music")
    assert not is_stop_command_text("please cancel that")
    assert not is_stop_command_text("stop now")
    assert not is_stop_command_text("")
