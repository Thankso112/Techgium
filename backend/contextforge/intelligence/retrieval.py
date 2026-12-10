"""Hybrid dense + BM25 retrieval, query router, adaptive stopping, and budgeted context reconstruction."""

from __future__ import annotations

import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from rank_bm25 import BM25Okapi

from contextforge.domain.enums import MemoryTier, NodeStatus
from contextforge.domain.models import MemoryNode
from contextforge.intelligence.embeddings import cosine_similarity, estimate_tokens
from contextforge.intelligence.interfaces import EmbeddingProvider, VectorStoreAdapter
from contextforge.intelligence.models import (
    ContextReconstructionResult,
    HeldCommit,
    PendingWriteEntry,
    QueryRoute,
    RetrievedCandidate,
)

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")


class RuleBasedQueryRouter:
    """Routes queries to Precision-Priority, Recall-Priority, or Judgment strategy."""

    _JUDGMENT_TERMS = (
        "conflict",
        "contradict",
        "consistent",
        "inconsistent",
        "disagree",
        "verify",
        "check if",
        "mismatch",
        "which is true",
    )
    _PRECISION_TERMS = (
        "exact",
        "budget",
        "deadline",
        "due",
        "language",
        "constraint",
        "how much",
        "what is the",
        "when is",
        "limit",
        "price",
        "cost",
        "must",
    )

    def route(self, query: str) -> QueryRoute:
        q = query.lower()
        if any(term in q for term in self._JUDGMENT_TERMS):
            return QueryRoute.JUDGMENT
        if any(term in q for term in self._PRECISION_TERMS):
            return QueryRoute.PRECISION_PRIORITY
        return QueryRoute.RECALL_PRIORITY


@dataclass
class _CandidateRecord:
    logical_node_id: str
    content: str
    summary: str | None
    facets: dict[str, Any]
    qa_pairs: list[dict[str, str]]
    confidence: int
    tier: MemoryTier
    pinned: bool
    source: str  # "committed" | "pending_overlay"
    searchable_text: str


class HybridRetriever:
    """Confidence-weighted hybrid dense + BM25 retriever with adaptive stopping and budget control."""

    def __init__(
        self,
        embedder: EmbeddingProvider,
        vector_store: VectorStoreAdapter,
        router: RuleBasedQueryRouter | None = None,
        *,
        adaptive_coverage_target: float = 1.65,
        min_confidence_for_stop: float = 0.35,
    ) -> None:
        self.embedder = embedder
        self.vector_store = vector_store
        self.router = router or RuleBasedQueryRouter()
        self.adaptive_coverage_target = adaptive_coverage_target
        self.min_confidence_for_stop = min_confidence_for_stop

    async def retrieve_and_reconstruct(
        self,
        session_id: str,
        branch_name: str,
        query: str,
        *,
        committed_nodes: Sequence[MemoryNode],
        pending_entries: Sequence[PendingWriteEntry] = (),
        held_commits: Sequence[HeldCommit] = (),
        token_budget: int = 800,
        route_override: QueryRoute | None = None,
        enable_adaptive_stopping: bool = True,
    ) -> ContextReconstructionResult:
        started = time.perf_counter()
        route = route_override or self.router.route(query)

        # Build unified subtree-isolated candidate pool (committed + pending overlay)
        pool: list[_CandidateRecord] = []
        allowed_ids: set[str] = set()

        for node in committed_nodes:
            if node.status in (NodeStatus.TOMBSTONED, NodeStatus.QUARANTINED):
                continue
            qa_pairs = node.extra_views.get("qa_pairs", []) if isinstance(node.extra_views, dict) else []
            searchable = self._build_searchable_text(node.content, node.summary, node.facets, qa_pairs)
            pool.append(
                _CandidateRecord(
                    logical_node_id=node.id,
                    content=node.content,
                    summary=node.summary,
                    facets=node.facets,
                    qa_pairs=qa_pairs,
                    confidence=node.confidence,
                    tier=node.tier,
                    pinned=node.retention_policy.pin,
                    source="committed",
                    searchable_text=searchable,
                )
            )
            allowed_ids.add(node.id)

        for pend in pending_entries:
            d = pend.node_draft
            if d.status in (NodeStatus.TOMBSTONED, NodeStatus.QUARANTINED):
                continue
            pid = d.id or pend.pending_id
            qa_pairs = d.extra_views.get("qa_pairs", []) if isinstance(d.extra_views, dict) else []
            searchable = self._build_searchable_text(d.content, d.summary, d.facets, qa_pairs)
            pool.append(
                _CandidateRecord(
                    logical_node_id=pid,
                    content=d.content,
                    summary=d.summary,
                    facets=d.facets,
                    qa_pairs=qa_pairs,
                    confidence=d.confidence,
                    tier=d.tier,
                    pinned=d.retention_policy.pin,
                    source="pending_overlay",
                    searchable_text=searchable,
                )
            )

        if not pool:
            return ContextReconstructionResult(
                query=query,
                route=route,
                token_budget=token_budget,
                total_tokens_used=0,
                stopped_early=False,
                stop_reason="no_candidates",
                held_conflicts=list(held_commits) if route == QueryRoute.JUDGMENT else [],
                retrieval_latency_ms=round((time.perf_counter() - started) * 1000.0, 3),
            )

        # 1. Dense scores via VectorStoreAdapter (for committed) + inline embed (for pending overlay)
        query_vec = (await self.embedder.embed([query]))[0]
        dense_scores: dict[str, float] = {}
        if allowed_ids:
            hits = await self.vector_store.query(
                session_id,
                branch_name,
                query_vec,
                top_k=len(allowed_ids),
                allowed_node_ids=allowed_ids,
            )
            for h in hits:
                dense_scores[h.logical_node_id] = max(0.0, float(h.score))

        # Score any committed nodes missing from vector store or pending overlay nodes directly
        missing_dense = [c for c in pool if c.logical_node_id not in dense_scores]
        if missing_dense:
            vecs = await self.embedder.embed([c.searchable_text for c in missing_dense])
            for c, v in zip(missing_dense, vecs):
                dense_scores[c.logical_node_id] = max(0.0, cosine_similarity(query_vec, v))

        # 2. BM25 lexical scores
        tokenized_corpus = [_TOKEN_RE.findall(c.searchable_text.lower()) or ["_"] for c in pool]
        query_tokens = _TOKEN_RE.findall(query.lower())
        bm25_raw: list[float]
        if query_tokens:
            bm25 = BM25Okapi(tokenized_corpus)
            bm25_raw = [max(0.0, float(s)) for s in bm25.get_scores(query_tokens)]
        else:
            bm25_raw = [0.0 for _ in pool]
        max_bm25 = max(bm25_raw) if bm25_raw else 0.0
        bm25_norm = [s / max_bm25 if max_bm25 > 0.0 else 0.0 for s in bm25_raw]

        # 3. Route-specific fusion + confidence weighting
        if route == QueryRoute.PRECISION_PRIORITY:
            w_dense, w_bm25, k_cap = 0.35, 0.65, 5
        elif route == QueryRoute.JUDGMENT:
            w_dense, w_bm25, k_cap = 0.50, 0.50, 8
        else:  # RECALL_PRIORITY
            w_dense, w_bm25, k_cap = 0.70, 0.30, 10

        scored: list[tuple[_CandidateRecord, float, float, float]] = []
        for idx, cand in enumerate(pool):
            d_score = dense_scores.get(cand.logical_node_id, 0.0)
            b_score = bm25_norm[idx]
            facet_boost = 0.0
            if route == QueryRoute.PRECISION_PRIORITY:
                q_lower = query.lower()
                q_tok_set = set(query_tokens)
                cand_tok_set = set(tokenized_corpus[idx])
                exact_ids = {t for t in re.findall(r"[a-z]+[-_]\d+|\b\d+\b", q_lower)}
                if exact_ids and exact_ids <= cand_tok_set:
                    facet_boost += 0.35
                elif exact_ids and (exact_ids & cand_tok_set):
                    facet_boost += 0.15
                if cand.facets:
                    facet_tokens = set()
                    for k, v in cand.facets.items():
                        facet_tokens.update(_TOKEN_RE.findall(k.lower().replace("_", " ")))
                        facet_tokens.update(_TOKEN_RE.findall(str(v).lower().replace("_", " ")))
                    if q_tok_set & facet_tokens:
                        facet_boost += 0.15
            base_score = w_dense * d_score + w_bm25 * b_score + facet_boost
            conf_multiplier = 0.5 + 0.5 * (cand.confidence / 100.0)
            pin_boost = 1.15 if cand.pinned else 1.0
            tier_mult = 1.05 if cand.tier == MemoryTier.KEEP else (0.95 if cand.tier == MemoryTier.SUMMARIZE else 0.60)
            final_score = base_score * conf_multiplier * pin_boost * tier_mult
            scored.append((cand, d_score, b_score, final_score))

        scored.sort(key=lambda item: item[3], reverse=True)

        # 4. Adaptive stopping + budgeted context reconstruction with per-item reasons
        included: list[RetrievedCandidate] = []
        dropped: list[RetrievedCandidate] = []
        tokens_used = 0
        cumulative_evidence = 0.0
        stopped_early = False
        stop_reason: str | None = None

        for rank, (cand, d_score, b_score, w_score) in enumerate(scored):
            # Archive nodes are dropped unless route is RECALL_PRIORITY or JUDGMENT and budget allows
            if cand.tier == MemoryTier.ARCHIVE and route == QueryRoute.PRECISION_PRIORITY:
                dropped.append(
                    RetrievedCandidate(
                        logical_node_id=cand.logical_node_id,
                        dense_score=round(d_score, 4),
                        bm25_score=round(b_score, 4),
                        confidence=cand.confidence,
                        weighted_score=round(w_score, 4),
                        source=cand.source,
                        selected_view="dropped",
                        rendered_text="",
                        estimated_tokens=0,
                        included=False,
                        reason="dropped:archived_tier_skipped_for_precision_route",
                    )
                )
                continue

            if stopped_early:
                dropped.append(
                    RetrievedCandidate(
                        logical_node_id=cand.logical_node_id,
                        dense_score=round(d_score, 4),
                        bm25_score=round(b_score, 4),
                        confidence=cand.confidence,
                        weighted_score=round(w_score, 4),
                        source=cand.source,
                        selected_view="dropped",
                        rendered_text="",
                        estimated_tokens=0,
                        included=False,
                        reason=f"dropped:adaptive_stopping_cutoff ({stop_reason})",
                    )
                )
                continue

            # Pick best view that fits remaining token budget
            remaining = token_budget - tokens_used
            view_name, rendered, est_tok = self._choose_view_for_budget(cand, route, remaining)

            if view_name == "dropped":
                dropped.append(
                    RetrievedCandidate(
                        logical_node_id=cand.logical_node_id,
                        dense_score=round(d_score, 4),
                        bm25_score=round(b_score, 4),
                        confidence=cand.confidence,
                        weighted_score=round(w_score, 4),
                        source=cand.source,
                        selected_view="dropped",
                        rendered_text="",
                        estimated_tokens=estimate_tokens(cand.content),
                        included=False,
                        reason=f"dropped:exceeds_token_budget (remaining={remaining})",
                    )
                )
                continue

            tokens_used += est_tok
            cumulative_evidence += w_score
            reason = (
                f"included:{route.value}_match "
                f"(view={view_name}, score={w_score:.3f}, conf={cand.confidence}, source={cand.source})"
            )
            included.append(
                RetrievedCandidate(
                    logical_node_id=cand.logical_node_id,
                    dense_score=round(d_score, 4),
                    bm25_score=round(b_score, 4),
                    confidence=cand.confidence,
                    weighted_score=round(w_score, 4),
                    source=cand.source,
                    selected_view=view_name,
                    rendered_text=rendered,
                    estimated_tokens=est_tok,
                    included=True,
                    reason=reason,
                )
            )

            # Check adaptive stopping criteria once enough high-confidence evidence is gathered
            if enable_adaptive_stopping and len(included) >= 2:
                next_score = scored[rank + 1][3] if rank + 1 < len(scored) else 0.0
                if route == QueryRoute.PRECISION_PRIORITY and cumulative_evidence >= 0.85 and next_score < 0.25:
                    stopped_early = True
                    stop_reason = "precision_evidence_satisfied"
                elif cumulative_evidence >= self.adaptive_coverage_target and next_score < self.min_confidence_for_stop:
                    stopped_early = True
                    stop_reason = "sufficient_evidence_coverage"
                elif len(included) >= k_cap and rank + 1 < len(scored):
                    stopped_early = True
                    stop_reason = f"route_cap_reached:{k_cap}"

        return ContextReconstructionResult(
            query=query,
            route=route,
            token_budget=token_budget,
            total_tokens_used=tokens_used,
            stopped_early=stopped_early,
            stop_reason=stop_reason,
            included_items=included,
            dropped_items=dropped,
            held_conflicts=list(held_commits) if route == QueryRoute.JUDGMENT else [],
            retrieval_latency_ms=round((time.perf_counter() - started) * 1000.0, 3),
        )

    def _build_searchable_text(
        self,
        content: str,
        summary: str | None,
        facets: dict[str, Any],
        qa_pairs: list[dict[str, Any]],
    ) -> str:
        parts = [content]
        if summary and summary != content:
            parts.append(summary)
        if facets:
            parts.append(
                " ".join(
                    f"{k.replace('_', ' ')} {str(v).replace('_', ' ')}"
                    for k, v in facets.items()
                )
            )
        for qa in qa_pairs:
            parts.append(f"{qa.get('question', '')} {qa.get('answer', '')}")
        return " ".join(parts)

    def _choose_view_for_budget(
        self,
        cand: _CandidateRecord,
        route: QueryRoute,
        remaining_budget: int,
    ) -> tuple[str, str, int]:
        if remaining_budget <= 0:
            return "dropped", "", 0

        facet_prefix = (
            f"Facets={cand.facets} | " if cand.facets else ""
        )
        full_text = f"[{cand.logical_node_id}] {facet_prefix}{cand.content}"
        full_tok = estimate_tokens(full_text)

        # Prefer full content for KEEP/PRECISION if within budget
        if (cand.tier == MemoryTier.KEEP or route == QueryRoute.PRECISION_PRIORITY) and full_tok <= remaining_budget:
            return "content", full_text, full_tok

        # Otherwise try compressed summary+facets view
        if cand.summary:
            sum_text = f"[{cand.logical_node_id}] {facet_prefix}{cand.summary}"
            sum_tok = estimate_tokens(sum_text)
            if sum_tok <= remaining_budget:
                return "summary+facets", sum_text, sum_tok

        # Try full content if summary wasn't set or if it fits
        if full_tok <= remaining_budget:
            return "content", full_text, full_tok

        # Finally try compact QA pairs view
        if cand.qa_pairs:
            qa_str = " | ".join(
                f"Q: {qa.get('question', '')} A: {qa.get('answer', '')}"
                for qa in cand.qa_pairs[:2]
            )
            qa_text = f"[{cand.logical_node_id}] {qa_str}"
            qa_tok = estimate_tokens(qa_text)
            if qa_tok <= remaining_budget:
                return "qa_pairs", qa_text, qa_tok

        return "dropped", "", 0
