"""Swappable embedding providers and token estimation utilities."""

from __future__ import annotations

import asyncio
import hashlib
import math
import re
from collections.abc import Sequence

import numpy as np

_WORD_RE = re.compile(r"[A-Za-z0-9_]+")


def estimate_tokens(text: str) -> int:
    """Fast deterministic token estimator (~1.3 tokens per word / 4 chars fallback)."""
    if not text:
        return 0
    words = len(text.split())
    chars = max(1, math.ceil(len(text) / 4))
    return max(1, math.ceil((words * 1.3 + chars) / 2))


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity in [-1.0, 1.0] for two numeric vectors."""
    if not a or not b or len(a) != len(b):
        return 0.0
    va = np.asarray(a, dtype=np.float32)
    vb = np.asarray(b, dtype=np.float32)
    na = float(np.linalg.norm(va))
    nb = float(np.linalg.norm(vb))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return float(np.dot(va, vb) / (na * nb))


class DeterministicHashEmbeddingProvider:
    """Lightweight deterministic n-gram feature-hashing embedder for fast unit tests and fallback."""

    def __init__(self, dimension: int = 128) -> None:
        self._dimension = dimension

    @property
    def dimension(self) -> int:
        return self._dimension

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vec = np.zeros(self._dimension, dtype=np.float32)
            tokens = _WORD_RE.findall(text.lower())
            # Unigrams + bigrams for semantic-ish lexical overlap
            grams = list(tokens) + [f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1)]
            for gram in grams:
                digest = hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest()
                idx = int.from_bytes(digest[:4], "little") % self._dimension
                sign = 1.0 if (digest[4] & 1) == 0 else -1.0
                vec[idx] += sign
            norm = float(np.linalg.norm(vec))
            if norm > 0.0:
                vec /= norm
            vectors.append(vec.tolist())
        return vectors


class SentenceTransformerEmbeddingProvider:
    """Real local sentence-transformers embedding provider (lazy-loaded)."""

    def __init__(
        self,
        model_name: str = "sentence-transformers/all-MiniLM-L6-v2",
        *,
        device: str = "cpu",
    ) -> None:
        self.model_name = model_name
        self.device = device
        self._model = None
        self._dim: int | None = None

    def _ensure_model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name, device=self.device)
            dim_fn = getattr(
                self._model,
                "get_embedding_dimension",
                self._model.get_sentence_embedding_dimension,
            )
            self._dim = int(dim_fn())
        return self._model

    @property
    def dimension(self) -> int:
        model = self._ensure_model()
        assert self._dim is not None
        _ = model
        return self._dim

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._ensure_model()

        def _encode() -> list[list[float]]:
            arr = model.encode(
                list(texts),
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            )
            return arr.astype(np.float32).tolist()

        return await asyncio.to_thread(_encode)
