"""llm.friendly_error — raw litellm exceptions become actionable messages.

Provider comes from the settings at call time (conftest's isolated_db patches
llm.get_settings), so each test builds the Settings it needs via monkeypatch.
"""
import litellm
import pytest

import llm
from config import Settings


@pytest.fixture
def use_settings(monkeypatch):
    def _apply(**overrides):
        s = Settings(db_path="unused.db", **overrides)
        monkeypatch.setattr(llm, "get_settings", lambda: s)
        return s
    return _apply


# --- Ollama ------------------------------------------------------------------


def test_ollama_connection_refused(use_settings):
    use_settings(llm_provider="ollama", ollama_base_url="http://localhost:11434")
    e = litellm.APIConnectionError(
        "Connection refused", llm_provider="ollama", model="ollama_chat/llama3.1:8b"
    )
    msg = llm.friendly_error(e)
    assert "http://localhost:11434" in msg
    assert "running" in msg
    assert "Connection refused" not in msg  # raw detail replaced, not appended


def test_ollama_timeout_names_the_model(use_settings):
    use_settings(llm_provider="ollama")
    e = litellm.Timeout("timed out", model="ollama_chat/llama3.1:8b", llm_provider="ollama")
    msg = llm.friendly_error(e)
    assert "'llama3.1:8b'" in msg  # ollama_chat/ prefix stripped
    assert "too long" in msg


def test_ollama_model_not_pulled(use_settings):
    use_settings(llm_provider="ollama", ollama_model="llama3.1:8b")
    e = litellm.NotFoundError(
        'model "llama3.1:8b" not found, try pulling it first',
        model="ollama_chat/llama3.1:8b",
        llm_provider="ollama",
    )
    msg = llm.friendly_error(e)
    assert "ollama pull llama3.1:8b" in msg


def test_ollama_not_found_wrapped_as_bad_request(use_settings):
    # Ollama 404s sometimes surface as BadRequestError — the substring check
    # still routes them to the pull-it message.
    use_settings(llm_provider="ollama", ollama_model="llava")
    e = litellm.BadRequestError(
        'model "llava" not found', model="ollama_chat/llava", llm_provider="ollama"
    )
    assert "ollama pull llava" in llm.friendly_error(e)


def test_ollama_vision_model_named_from_exception(use_settings):
    # The failing call's model (vision) wins over the configured chat model.
    use_settings(llm_provider="ollama", ollama_model="llama3.1:8b")
    e = litellm.NotFoundError(
        "not found", model="ollama_chat/llava", llm_provider="ollama"
    )
    assert "'llava'" in llm.friendly_error(e)


# --- Cloud providers -----------------------------------------------------------


def test_claude_missing_key(use_settings):
    use_settings(llm_provider="claude", anthropic_api_key="")
    e = litellm.AuthenticationError("no api key", llm_provider="anthropic", model="claude-sonnet-4-6")
    msg = llm.friendly_error(e)
    assert "No Anthropic API key" in msg
    assert "Settings" in msg


def test_claude_rejected_key(use_settings):
    use_settings(llm_provider="claude", anthropic_api_key="sk-ant-bad")
    e = litellm.AuthenticationError("invalid x-api-key", llm_provider="anthropic", model="m")
    assert "rejected" in llm.friendly_error(e)


def test_cloud_rate_limit(use_settings):
    use_settings(llm_provider="openai", openai_api_key="sk-x")
    e = litellm.RateLimitError("429", llm_provider="openai", model="gpt-4o")
    msg = llm.friendly_error(e)
    assert "OpenAI" in msg
    assert "rate limit" in msg


def test_cloud_unknown_model(use_settings):
    use_settings(llm_provider="claude", anthropic_api_key="sk-x")
    e = litellm.NotFoundError("404", model="claude-nope", llm_provider="anthropic")
    assert "'claude-nope'" in llm.friendly_error(e)


def test_cloud_connection_error(use_settings):
    use_settings(llm_provider="gemini", google_api_key="k")
    e = litellm.APIConnectionError("getaddrinfo failed", llm_provider="gemini", model="m")
    msg = llm.friendly_error(e)
    assert "Google" in msg
    assert "internet" in msg


def test_nvidia_missing_key(use_settings):
    use_settings(llm_provider="nvidia", nvidia_api_key="")
    e = litellm.AuthenticationError("no api key", llm_provider="nvidia", model="nvidia_nim/m")
    msg = llm.friendly_error(e)
    assert "No NVIDIA NIM API key" in msg
    assert "Settings" in msg


def test_groq_missing_key(use_settings):
    use_settings(llm_provider="groq", groq_api_key="")
    e = litellm.AuthenticationError("no api key", llm_provider="groq", model="groq/m")
    msg = llm.friendly_error(e)
    assert "No Groq API key" in msg
    assert "Settings" in msg


# --- Pass-through ---------------------------------------------------------------


def test_non_llm_exception_passes_through(use_settings):
    use_settings(llm_provider="ollama")  # even under ollama, no rewording
    e = ValueError("No such pending approval — it may have expired")
    assert llm.friendly_error(e) == str(e)
