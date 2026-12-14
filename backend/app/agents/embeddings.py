"""OpenAI-compatible embeddings + in-memory RAG index for tool rows.

No vector database: indexes live in process memory, keyed by tool response hash
and provider; embeddings provider configuration is cached at runtime like LLM.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
import httpx

from app.runtime.llm_config import request_headers
from app.settings import get_settings

BATCH_SIZE = 64
EMBED_TIMEOUT_SECONDS = 60.0
MAX_INDEXES = 8


class EmbeddingsError(RuntimeError):
    """Embeddings provider is unavailable or returned an unusable response."""


@dataclass(frozen=True)
class EmbeddingRuntimeConfig:
    base_url: str
    model: str
    api_key: str | None = None
    auth_type: str = "bearer"
    auth_header: str = "Authorization"
    auth_prefix: str = "Bearer "


_config: EmbeddingRuntimeConfig | None = None
_indexes: dict[str, tuple[float, list[list[float]], list[str]]] = {}
_index_lock = asyncio.Lock()


def set_config(config: EmbeddingRuntimeConfig | None) -> None:
    global _config
    _config = config


def get_config() -> EmbeddingRuntimeConfig | None:
    return _config


async def _embed_batch(
    batch: list[str], config: EmbeddingRuntimeConfig
) -> list[list[float]]:
    url = f"{config.base_url.rstrip('/')}/embeddings"
    headers = request_headers(
        config.api_key,
        config.auth_type,
        config.auth_header,
        config.auth_prefix,
    )
    try:
        async with httpx.AsyncClient(
            timeout=EMBED_TIMEOUT_SECONDS,
            verify=get_settings().egress_verify,
        ) as client:
            response = await client.post(
                url,
                json={"model": config.model, "input": batch},
                headers=headers or None,
            )
    except Exception as exc:  # noqa: BLE001 - surface as tool error
        raise EmbeddingsError(f"{type(exc).__name__}: {exc}") from exc
    if response.status_code >= 400:
        raise EmbeddingsError(
            f"HTTP {response.status_code}: {response.text[:300]}"
        )
    try:
        data = response.json().get("data") or []
        ordered = sorted(data, key=lambda item: int(item.get("index", 0)))
        vectors = [list(map(float, item["embedding"])) for item in ordered]
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise EmbeddingsError(f"invalid embeddings response: {exc}") from exc
    if len(vectors) != len(batch):
        raise EmbeddingsError(
            f"expected {len(batch)} embeddings, got {len(vectors)}"
        )
    dimensions = len(vectors[0])
    if dimensions == 0 or any(len(vector) != dimensions for vector in vectors):
        raise EmbeddingsError("embeddings have inconsistent dimensions")
    return vectors


async def embed_texts(
    texts: list[str], config: EmbeddingRuntimeConfig | None = None
) -> list[list[float]]:
    if not texts:
        return []
    active = config or get_config()
    if active is None or not active.base_url or not active.model:
        raise EmbeddingsError("provider is not configured")
    vectors: list[list[float]] = []
    for start in range(0, len(texts), BATCH_SIZE):
        vectors.extend(await _embed_batch(texts[start : start + BATCH_SIZE], active))
    return vectors


async def test_config(config: EmbeddingRuntimeConfig) -> int:
    vectors = await embed_texts(["ping"], config)
    return len(vectors[0])


def _cosine_top(
    query: list[float], vectors: list[list[float]], top_k: int
) -> list[tuple[int, float]]:
    try:
        import numpy as np
    except ImportError as exc:  # pragma: no cover - dependency is required
        raise EmbeddingsError("numpy is not installed") from exc
    matrix = np.asarray(vectors, dtype=float)
    vector = np.asarray(query, dtype=float)
    if matrix.ndim != 2 or vector.shape[0] != matrix.shape[1]:
        raise EmbeddingsError("query and index dimensions differ")
    matrix_norm = np.linalg.norm(matrix, axis=1)
    vector_norm = np.linalg.norm(vector)
    if vector_norm == 0:
        raise EmbeddingsError("query embedding is zero")
    scores = matrix.dot(vector) / (
        np.where(matrix_norm == 0, 1.0, matrix_norm) * vector_norm
    )
    order = np.argsort(scores)[::-1][:top_k]
    return [(int(index), float(scores[index])) for index in order]


async def retrieve(
    chunks: list[str],
    query: str,
    *,
    cache_key: str,
    top_k: int,
    max_chunks: int,
    ttl: int,
    config: EmbeddingRuntimeConfig | None = None,
) -> list[tuple[int, float]]:
    """Return ``(chunk_index, score)`` for the closest chunks."""
    if not chunks or not query.strip():
        return []
    active = config or get_config()
    if active is None:
        raise EmbeddingsError("provider is not configured")
    key = f"{cache_key}:{active.base_url}:{active.model}"
    now = time.monotonic()
    cached = _indexes.get(key)
    limit = max(ttl, 60)
    if cached is not None and now - cached[0] <= limit:
        vectors, texts = cached[1], cached[2]
    else:
        texts = chunks[:max_chunks]
        vectors = await embed_texts(texts, active)
        async with _index_lock:
            if len(_indexes) >= MAX_INDEXES:
                oldest = min(_indexes, key=lambda item: _indexes[item][0])
                _indexes.pop(oldest, None)
            _indexes[key] = (now, vectors, texts)
    query_vector = (await embed_texts([query], active))[0]
    return _cosine_top(query_vector, vectors, min(top_k, len(vectors)))


async def clear_indexes_for_tests() -> None:
    async with _index_lock:
        _indexes.clear()
