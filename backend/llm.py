"""Milestone AO — the single completion wrapper.

Every `litellm.acompletion` call in the app routes through here so that (1) each
call's wall-clock latency and token usage land in the `llm_metrics` table, and
(2) a transient provider hiccup (Ollama refusing a connection, a 5xx) is retried
once instead of costing a whole turn. The response is returned unchanged — this
is instrumentation, not a new abstraction over litellm.

Two entry points because streaming is fundamentally different:
- `acomplete(kwargs, context)` — non-streaming. Timed, retried once, metric
  recorded from `response.usage`.
- `astream(kwargs, context)` — streaming. Wrapped for timing only and NEVER
  retried mid-flight (a partially consumed stream can't be safely replayed);
  usage is recorded if the final chunk carries it, else latency-only.

`context` is a short label (chat|stream|task|heartbeat|sleep|monitor|setup) so
the metrics can be sliced per call-site when a model swap is evaluated.
"""
import asyncio
import logging
import time

import litellm

import memory
from config import get_settings

log = logging.getLogger("jarvis.llm")

# Transient, worth one retry: a refused/dropped connection, a request timeout,
# or a 5xx-class provider error. NOT RateLimitError / bad-request — retrying
# those just wastes another round-trip.
_RETRYABLE = (
    litellm.APIConnectionError,
    litellm.Timeout,
    litellm.InternalServerError,
    litellm.ServiceUnavailableError,
)
_RETRY_BACKOFF_SECONDS = 0.5


# The litellm exception types friendly_error knows how to explain. Anything
# else (tool ValueErrors, approval lookups, plain bugs) passes through as
# str(e) untouched.
_LLM_ERRORS = (
    litellm.Timeout,
    litellm.APIConnectionError,
    litellm.ServiceUnavailableError,
    litellm.InternalServerError,
    litellm.AuthenticationError,
    litellm.NotFoundError,
    litellm.RateLimitError,
    litellm.BadRequestError,
)

_PROVIDER_LABELS = {"claude": "Anthropic", "openai": "OpenAI", "gemini": "Google", "nvidia": "NVIDIA NIM", "groq": "Groq"}

_PROVIDER_KEY_FIELDS = {
    "claude": "anthropic_api_key",
    "openai": "openai_api_key",
    "gemini": "google_api_key",
    "nvidia": "nvidia_api_key",
    "groq": "groq_api_key",
}


def _failed_model(e: Exception, settings) -> str:
    """The model the failing call actually named (litellm attaches .model),
    stripped of the ollama_chat/ routing prefix; falls back to the configured
    chat model so the message can always name something pullable."""
    model = getattr(e, "model", None) or ""
    if not model and settings.llm_provider == "ollama":
        model = settings.ollama_model
    return model.removeprefix("ollama_chat/").removeprefix("ollama/")


def friendly_error(e: Exception) -> str:
    """Turn a raw litellm exception into a short, actionable user-facing message
    ("Ollama isn't running — start it") instead of the provider traceback. Used
    at every catch site that shows the user an error (chat routes, device
    _fail, the task wrapper, the Telegram bridge). Non-LLM exceptions fall
    through as str(e)."""
    if not isinstance(e, _LLM_ERRORS):
        return str(e)
    settings = get_settings()
    provider = settings.llm_provider

    if provider == "ollama":
        model = _failed_model(e, settings)
        if isinstance(e, litellm.Timeout):
            return (
                f"Ollama took too long to respond — '{model}' may still be loading "
                "into memory, or the machine is busy. Try again in a moment."
            )
        if isinstance(e, (litellm.APIConnectionError, litellm.ServiceUnavailableError)):
            return (
                f"I couldn't reach Ollama at {settings.ollama_base_url} — it doesn't "
                "look like it's running. Start the Ollama app (or run `ollama serve`) "
                "and try again."
            )
        if isinstance(e, litellm.NotFoundError) or "not found" in str(e).lower():
            return (
                f"Ollama doesn't have the model '{model}' downloaded — install it "
                f"from Settings → AI, or run `ollama pull {model}`."
            )
        if isinstance(e, litellm.InternalServerError):
            return (
                f"Ollama hit an internal error running '{model}' — it may have run "
                "out of memory. Try again, or check the Ollama logs."
            )
        return f"Ollama request failed: {e}"

    label = _PROVIDER_LABELS.get(provider, provider)
    if isinstance(e, litellm.AuthenticationError):
        key_field = _PROVIDER_KEY_FIELDS.get(provider)
        if key_field and not getattr(settings, key_field):
            return f"No {label} API key is configured — add one in Settings → AI."
        return f"The {label} API rejected the configured API key — check it in Settings → AI."
    if isinstance(e, litellm.NotFoundError):
        model = _failed_model(e, settings)
        named = f"the model '{model}'" if model else "the configured model"
        return f"The {label} API doesn't recognize {named} — pick a different model in Settings → AI."
    if isinstance(e, litellm.RateLimitError):
        return (
            f"The {label} API rate limit (or usage quota) was hit — wait a bit and "
            "try again, or check your plan and billing."
        )
    if isinstance(e, litellm.Timeout):
        return f"The {label} API took too long to respond — try again in a moment."
    if isinstance(e, (litellm.APIConnectionError, litellm.ServiceUnavailableError)):
        return f"I couldn't reach the {label} API — check the internet connection and try again."
    if isinstance(e, litellm.InternalServerError):
        return f"The {label} API had a server error — this is usually temporary; try again shortly."
    return str(e)


def _usage_tokens(response) -> tuple[int | None, int | None]:
    usage = getattr(response, "usage", None)
    if usage is None:
        return None, None
    return getattr(usage, "prompt_tokens", None), getattr(usage, "completion_tokens", None)


async def acomplete(kwargs: dict, context: str):
    """Non-streaming completion with one transient retry + metrics. Returns the
    litellm response object unchanged."""
    start = time.monotonic()
    retried = 0
    while True:
        try:
            response = await litellm.acompletion(**kwargs)
            break
        except _RETRYABLE as e:
            if retried:
                # Second failure — record what we can (latency + retried) then
                # surface the error to the caller.
                await memory.record_llm_metric(
                    context, kwargs.get("model", ""),
                    int((time.monotonic() - start) * 1000), None, None, retried=1,
                )
                raise
            retried = 1
            log.warning("llm[%s] transient failure, retrying once: %s", context, e)
            await asyncio.sleep(_RETRY_BACKOFF_SECONDS)
    prompt_tokens, completion_tokens = _usage_tokens(response)
    await memory.record_llm_metric(
        context, kwargs.get("model", ""),
        int((time.monotonic() - start) * 1000), prompt_tokens, completion_tokens,
        retried=retried,
    )
    return response


async def astream(kwargs: dict, context: str):
    """Streaming completion — timing only, no retry. Returns an async generator
    of chunks; the metric is recorded once the stream is exhausted (or the
    consumer stops), with usage from whichever chunk carried it."""
    start = time.monotonic()
    stream = await litellm.acompletion(**kwargs, stream=True)

    async def _instrumented():
        prompt_tokens = completion_tokens = None
        try:
            async for chunk in stream:
                usage = getattr(chunk, "usage", None)
                if usage is not None:
                    prompt_tokens = getattr(usage, "prompt_tokens", None)
                    completion_tokens = getattr(usage, "completion_tokens", None)
                yield chunk
        finally:
            await memory.record_llm_metric(
                context, kwargs.get("model", ""),
                int((time.monotonic() - start) * 1000), prompt_tokens, completion_tokens,
                retried=0,
            )

    return _instrumented()
