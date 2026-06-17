import os

import litellm

from config import Settings, get_settings

SYSTEM_PROMPT = (
    "You are Jarvis, a personal AI assistant. You are direct, efficient, and capable. "
    "You help with research, communication, computer tasks, and remembering things about your user. "
    "Be concise unless the user asks for depth."
)

_PROVIDER_MODELS: dict[str, str] = {
    "claude": "claude-sonnet-4-6",
    "openai": "gpt-4o",
    "gemini": "gemini/gemini-1.5-pro",
}


def setup_llm(settings: Settings) -> None:
    """Push API keys into the environment so LiteLLM picks them up automatically."""
    if settings.anthropic_api_key:
        os.environ["ANTHROPIC_API_KEY"] = settings.anthropic_api_key
    if settings.openai_api_key:
        os.environ["OPENAI_API_KEY"] = settings.openai_api_key
    if settings.google_api_key:
        os.environ["GEMINI_API_KEY"] = settings.google_api_key


def _resolve_model(settings: Settings) -> str:
    if settings.llm_provider == "ollama":
        return f"ollama/{settings.ollama_model}"
    return _PROVIDER_MODELS.get(settings.llm_provider, "claude-sonnet-4-6")


async def chat(message: str, history: list[dict] | None = None) -> str:
    settings = get_settings()

    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    if history:
        messages.extend(history)
    messages.append({"role": "user", "content": message})

    kwargs: dict = {
        "model": _resolve_model(settings),
        "messages": messages,
    }
    if settings.llm_provider == "ollama":
        kwargs["api_base"] = settings.ollama_base_url

    response = await litellm.acompletion(**kwargs)
    return response.choices[0].message.content
