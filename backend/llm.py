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
