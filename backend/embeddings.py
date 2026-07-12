"""Milestone AB — text embeddings (local Ollama) + cosine ranking.

Embeddings go through the same LiteLLM/Ollama plumbing as chat, using a small
model (`nomic-embed-text`, runs acceptably on CPU). Vectors are compared with a
plain numpy cosine — at single-user scale a brute-force scan over a few hundred
rows is ~1ms, so there is deliberately no ANN index or vector-DB service (see
semantic.py). Every entry point degrades to None/empty on failure so a missing
model or a down Ollama never breaks the memory paths that call it.
"""
import logging

import litellm
import numpy as np

from config import get_settings

logger = logging.getLogger(__name__)


async def embed(text: str) -> list[float] | None:
    """Embed one string, or None for empty text / any embedding failure."""
    text = (text or "").strip()
    if not text:
        return None
    settings = get_settings()
    try:
        resp = await litellm.aembedding(
            model=f"ollama/{settings.embedding_model}",
            input=[text],
            api_base=settings.ollama_base_url,
        )
        return resp.data[0]["embedding"]
    except Exception as e:
        logger.warning("embedding failed (%s); is '%s' pulled?", e, settings.embedding_model)
        return None


def to_blob(vec) -> bytes:
    return np.asarray(vec, dtype=np.float32).tobytes()


def from_blob(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float32)


def rank(query_vec, items: list[tuple], k: int) -> list[tuple]:
    """Top-k `(payload, score)` by cosine similarity. `items` is a list of
    `(payload, vector_blob)`; mismatched-dimension or zero vectors are skipped so
    a changed embedding model can't crash recall."""
    q = np.asarray(query_vec, dtype=np.float32)
    qn = float(np.linalg.norm(q))
    if qn == 0.0:
        return []
    scored = []
    for payload, blob in items:
        v = from_blob(blob)
        vn = float(np.linalg.norm(v))
        if vn == 0.0 or v.shape != q.shape:
            continue
        scored.append((payload, float(np.dot(q, v) / (qn * vn))))
    scored.sort(key=lambda t: t[1], reverse=True)
    return scored[:k]
