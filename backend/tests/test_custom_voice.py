from types import SimpleNamespace

import pytest

import voice


def test_custom_piper_model_is_confined_to_voice_models(monkeypatch, tmp_path):
    monkeypatch.setattr(voice, "_VOICE_MODELS_DIR", tmp_path)
    monkeypatch.setattr(voice, "get_settings", lambda: SimpleNamespace(custom_piper_model="../../outside.onnx"))

    assert voice.custom_piper_model_path() == tmp_path / "outside.onnx"


def test_custom_piper_model_requires_onnx_filename(monkeypatch):
    monkeypatch.setattr(voice, "get_settings", lambda: SimpleNamespace(custom_piper_model="voice.json"))

    with pytest.raises(RuntimeError, match=".onnx filename"):
        voice.custom_piper_model_path()
