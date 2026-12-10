"""Swappable abstract protocols for embeddings, NLI, facets, multi-view, boundary, and vector stores."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol, runtime_checkable

from contextforge.domain.enums import MemoryTier
from contextforge.domain.models import MemoryNode
from contextforge.intelligence.models import (
    BoundaryShiftResult,
    FacetExtractionResult,
    MultiViewPayload,
    NLIResult,
    QueryRoute,
    ValuationResult,
    VectorDocument,
    VectorSearchHit,
)


@runtime_checkable
class EmbeddingProvider(Protocol):
    """Swappable dense sentence embedding provider."""

    @property
    def dimension(self) -> int: ...

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed a batch of texts into L2-normalized dense vectors."""
        ...


@runtime_checkable
class NLIModel(Protocol):
    """Swappable zero-shot Natural Language Inference model (e.g. DeBERTa-v3)."""

    async def infer(self, premise: str, hypothesis: str) -> NLIResult:
        """Score entailment / neutral / contradiction between premise and hypothesis."""
        ...


@runtime_checkable
class IntelligenceFacetExtractor(Protocol):
    """Swappable structured facet extractor."""

    async def extract_facets(self, text: str) -> FacetExtractionResult:
        """Extract structured key-value facets (budget, reply_language, deadlines, constraints)."""
        ...


@runtime_checkable
class MultiViewGenerator(Protocol):
    """Generates summary, QA pairs, and facet consolidation for non-archived nodes."""

    async def generate(
        self,
        content: str,
        facets: dict[str, Any],
        tier: MemoryTier,
    ) -> MultiViewPayload: ...


@runtime_checkable
class ValuationModel(Protocol):
    """Swappable async memory valuation model."""

    async def evaluate(
        self,
        text: str,
        *,
        facets: dict[str, Any],
        goal_text: str | None,
        existing_nodes: Sequence[MemoryNode],
        trust_level_weight: float = 1.0,
    ) -> ValuationResult: ...


@runtime_checkable
class BoundaryDetectorProtocol(Protocol):
    """Detects entity, time, location, or topic shifts to trigger auto-commits."""

    async def detect(
        self,
        incoming_text: str,
        recent_texts: Sequence[str],
    ) -> BoundaryShiftResult: ...


@runtime_checkable
class VectorStoreAdapter(Protocol):
    """Pluggable vector store adapter (ChromaDB, Qdrant, or in-memory)."""

    async def upsert(self, items: Sequence[VectorDocument]) -> None: ...

    async def delete(
        self,
        session_id: str,
        branch_name: str,
        logical_node_ids: Sequence[str],
    ) -> None: ...

    async def query(
        self,
        session_id: str,
        branch_name: str,
        query_vector: Sequence[float],
        top_k: int,
        *,
        allowed_node_ids: set[str] | None = None,
    ) -> list[VectorSearchHit]: ...


@runtime_checkable
class QueryRouterProtocol(Protocol):
    """Routes queries to Precision-Priority, Recall-Priority, or Judgment strategy."""

    def route(self, query: str) -> QueryRoute: ...
