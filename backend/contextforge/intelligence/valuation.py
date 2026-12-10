"""Asynchronous valuation pipeline: novelty (embedding + TF-IDF), goal relevance, confidence, tier."""

from __future__ import annotations

import math
import re
import time
from collections import Counter
from collections.abc import Sequence
from typing import Any

from contextforge.domain.enums import MemoryTier, NodeStatus
from contextforge.domain.models import MemoryNode
from contextforge.intelligence.embeddings import cosine_similarity, estimate_tokens
from contextforge.intelligence.interfaces import EmbeddingProvider
from contextforge.intelligence.models import ValuationResult

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")


def _tfidf_max_similarity(candidate: str, corpus: Sequence[str]) -> float:
    """Compute max TF-IDF cosine similarity between candidate and an existing corpus."""
    if not corpus:
        return 0.0
    docs = [candidate] + list(corpus)
    tokenized = [_TOKEN_RE.findall(d.lower()) for d in docs]
    if not tokenized[0]:
        return 0.0

    n_docs = len(docs)
    df: Counter[str] = Counter()
    for tokens in tokenized:
        df.update(set(tokens))

    def _vec(tokens: list[str]) -> dict[str, float]:
        tf = Counter(tokens)
        total = max(1, len(tokens))
        v: dict[str, float] = {}
        for term, cnt in tf.items():
            idf = math.log((1.0 + n_docs) / (1.0 + df[term])) + 1.0
            v[term] = (cnt / total) * idf
        return v

    cand_vec = _vec(tokenized[0])
    cand_norm = math.sqrt(sum(w * w for w in cand_vec.values()))
    if cand_norm == 0.0:
        return 0.0

    max_sim = 0.0
    for doc_tokens in tokenized[1:]:
        if not doc_tokens:
            continue
        doc_vec = _vec(doc_tokens)
        doc_norm = math.sqrt(sum(w * w for w in doc_vec.values()))
        if doc_norm == 0.0:
            continue
        dot = sum(w * doc_vec.get(t, 0.0) for t, w in cand_vec.items())
        sim = dot / (cand_norm * doc_norm)
        max_sim = max(max_sim, sim)
    return max(0.0, min(1.0, max_sim))


class HybridValuationModel:
    """Computes novelty (sentence-embedding + TF-IDF), goal relevance, confidence, and tier."""

    def __init__(
        self,
        embedder: EmbeddingProvider,
        *,
        keep_threshold: float = 0.62,
        summarize_threshold: float = 0.34,
    ) -> None:
        self.embedder = embedder
        self.keep_threshold = keep_threshold
        self.summarize_threshold = summarize_threshold

    async def evaluate(
        self,
        text: str,
        *,
        facets: dict[str, Any],
        goal_text: str | None,
        existing_nodes: Sequence[MemoryNode],
        trust_level_weight: float = 1.0,
    ) -> ValuationResult:
        started = time.perf_counter()
        active_corpus = [
            n.content for n in existing_nodes if n.status != NodeStatus.TOMBSTONED
        ]

        texts_to_embed = [text]
        if goal_text:
            texts_to_embed.append(goal_text)
        texts_to_embed.extend(active_corpus)

        vectors = await self.embedder.embed(texts_to_embed)
        turn_vec = vectors[0]
        offset = 1
        if goal_text:
            goal_vec = vectors[1]
            offset = 2
            raw_rel = cosine_similarity(turn_vec, goal_vec)
            goal_relevance = max(0.0, min(1.0, (raw_rel + 1.0) / 2.0 if raw_rel < 0 else raw_rel))
        else:
            goal_relevance = 0.55  # neutral baseline when no active task goal is specified

        existing_vecs = vectors[offset:]
        if existing_vecs:
            max_emb_sim = max(max(0.0, cosine_similarity(turn_vec, ev)) for ev in existing_vecs)
            embedding_distance = max(0.0, min(1.0, 1.0 - max_emb_sim))
        else:
            embedding_distance = 1.0

        max_tfidf_sim = _tfidf_max_similarity(text, active_corpus)
        tfidf_distance = max(0.0, min(1.0, 1.0 - max_tfidf_sim))

        novelty_score = round(0.6 * embedding_distance + 0.4 * tfidf_distance, 4)

        # Structured facets indicate high-value durable constraints/preferences
        facet_bonus = min(0.25, 0.12 * len(facets))
        signal_score = (0.45 * novelty_score + 0.40 * goal_relevance + facet_bonus) * trust_level_weight

        if facets and novelty_score >= 0.20 or signal_score >= self.keep_threshold:
            decision = MemoryTier.KEEP
        elif signal_score >= self.summarize_threshold:
            decision = MemoryTier.SUMMARIZE
        else:
            decision = MemoryTier.ARCHIVE

        raw_conf = round(
            min(
                100.0,
                max(
                    10.0,
                    (45.0 + 25.0 * goal_relevance + 15.0 * novelty_score + (15.0 if facets else 0.0))
                    * trust_level_weight,
                ),
            )
        )
        confidence = max(0, min(100, raw_conf))

        tokens_used = estimate_tokens(text) + (estimate_tokens(goal_text) if goal_text else 0)
        latency_ms = round((time.perf_counter() - started) * 1000.0, 3)

        rationale = (
            f"decision={decision.value} (novelty={novelty_score:.2f} [emb_dist={embedding_distance:.2f}, "
            f"tfidf_dist={tfidf_distance:.2f}], goal_rel={goal_relevance:.2f}, "
            f"facets={len(facets)}, confidence={confidence})"
        )
        return ValuationResult(
            decision=decision,
            novelty_score=novelty_score,
            embedding_distance=round(embedding_distance, 4),
            tfidf_distance=round(tfidf_distance, 4),
            goal_relevance=round(goal_relevance, 4),
            confidence=confidence,
            rationale=rationale,
            tokens_used=tokens_used,
            latency_ms=latency_ms,
        )
