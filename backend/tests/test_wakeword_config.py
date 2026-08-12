import config
import voice


def test_custom_wakeword_requires_a_personal_verifier(monkeypatch, tmp_path):
    model = tmp_path / "jarvis.onnx"
    model.write_bytes(b"model")
    mel = tmp_path / "melspectrogram.onnx"
    mel.write_bytes(b"mel")
    embedding = tmp_path / "embedding_model.onnx"
    embedding.write_bytes(b"embedding")
    verifier = tmp_path / "jarvis_verifier.pkl"

    monkeypatch.setattr(voice, "_JARVIS_WAKEWORD_MODEL_PATH", model)
    monkeypatch.setattr(voice, "_JARVIS_VERIFIER_PATH", verifier)
    monkeypatch.setattr(voice, "_MELSPEC_MODEL_PATH", mel)
    monkeypatch.setattr(voice, "_EMBEDDING_MODEL_PATH", embedding)
    monkeypatch.setattr(voice, "get_settings", lambda: config.Settings(wakeword_model="jarvis"))

    assert voice.wakeword_ready() is False
    verifier.write_bytes(b"verifier")
    assert voice.wakeword_ready() is True


def test_default_wakeword_does_not_need_custom_verifier(monkeypatch, tmp_path):
    model = tmp_path / "hey_jarvis_v0.1.onnx"
    model.write_bytes(b"model")
    mel = tmp_path / "melspectrogram.onnx"
    mel.write_bytes(b"mel")
    embedding = tmp_path / "embedding_model.onnx"
    embedding.write_bytes(b"embedding")

    monkeypatch.setattr(voice, "_WAKEWORD_MODEL_PATH", model)
    monkeypatch.setattr(voice, "_MELSPEC_MODEL_PATH", mel)
    monkeypatch.setattr(voice, "_EMBEDDING_MODEL_PATH", embedding)
    monkeypatch.setattr(voice, "get_settings", lambda: config.Settings(wakeword_model="hey_jarvis"))

    assert voice.wakeword_ready() is True
