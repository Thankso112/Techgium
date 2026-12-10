"""Pydantic v2 models for the Part B intelligence and retrieval layer."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from contextforge.domain.enums import MemoryTier
from contextforge.domain.models import MemoryNodeCreate


def _utcnow() -> datetime:
    return datetime.now(UTC)


class QueryRoute(StrEnum):
    """Retrieval strategy selected by the query router."""

    PRECISION_PRIORITY = "precision_priority"
    RECALL_PRIORITY = "recall_priority"
    JUDGMENT = "judgment"


class NLILabel(StrEnum):
    """Zero-shot NLI classification labels."""

    ENTAILMENT = "entailment"
    NEUTRAL = "neutral"
    CONTRADICTION = "contradiction"


class HeldCommitResolutionPolicy(StrEnum):
    """User policy options for resolving a held contradicting commit."""

    KEEP_EXISTING = "keep_existing"
    ACCEPT_NEW = "accept_new"
    MERGE_MANUAL = "merge_manual"


class QAPair(BaseModel):
    """Precomputed answerable QA pair for multi-view memory nodes."""

    question: str
    answer: str


class MultiViewPayload(BaseModel):
    """Multi-view representation stored on non-archived memory nodes."""

    facets: dict[str, Any] = Field(default_factory=dict)
    qa_pairs: list[QAPair] = Field(default_factory=list)
    summary: str = ""
    tokens_used: int = 0
    latency_ms: float = 0.0


class FacetExtractionResult(BaseModel):
    """Output of structured facet extraction."""

    facets: dict[str, Any] = Field(default_factory=dict)
    tokens_used: int = 0
    latency_ms: float = 0.0


class NLIResult(BaseModel):
    """Zero-shot NLI inference result."""

    label: NLILabel
    entailment_score: float = Field(ge=0.0, le=1.0)
    neutral_score: float = Field(ge=0.0, le=1.0)
    contradiction_score: float = Field(ge=0.0, le=1.0)
    latency_ms: float = 0.0


class ContradictionDetail(BaseModel):
    """Single deterministic or NLI-detected contradiction against an existing memory."""

    existing_node_id: str
    kind: str  # "deterministic_facet" | "nli_freetext"
    facet_key: str | None = None
    existing_value: Any = None
    incoming_value: Any = None
    nli_score: float | None = None
    reason: str


class ContradictionReport(BaseModel):
    """Aggregate result of deterministic + free-text NLI contradiction checking."""

    has_contradiction: bool
    used_nli: bool = False
    nli_latency_ms: float = 0.0
    nli_tokens_used: int = 0
    contradictions: list[ContradictionDetail] = Field(default_factory=list)


class ValuationResult(BaseModel):
    """Output of the asynchronous memory valuation pipeline."""

    decision: MemoryTier
    novelty_score: float = Field(ge=0.0, le=1.0)
    embedding_distance: float = Field(ge=0.0, le=1.0)
    tfidf_distance: float = Field(ge=0.0, le=1.0)
    goal_relevance: float = Field(ge=0.0, le=1.0)
    confidence: int = Field(ge=0, le=100)
    rationale: str
    tokens_used: int = 0
    latency_ms: float = 0.0


class PendingWriteEntry(BaseModel):
    """In-flight write visible via the read-your-writes pending overlay."""

    pending_id: str
    session_id: str
    branch_name: str
    node_draft: MemoryNodeCreate
    author: str
    created_at: datetime = Field(default_factory=_utcnow)


class HeldCommit(BaseModel):
    """A contradicting turn/commit held as pending and never applied to the DAG."""

    held_id: str
    session_id: str
    branch_name: str
    incoming_text: str
    proposed_node: MemoryNodeCreate
    contradiction_report: ContradictionReport
    author: str
    topic_label: str | None = None
    trigger_reason: str = "contradiction_held"
    status: str = "pending_resolution"
    created_at: datetime = Field(default_factory=_utcnow)


class BoundaryShiftResult(BaseModel):
    """Result of boundary detection over incoming turn vs recent context."""

    should_commit: bool
    trigger_reason: str | None = None
    shift_types: list[str] = Field(default_factory=list)  # entity, time, location, topic
    topic_label: str | None = None
    tokens_used: int = 0
    latency_ms: float = 0.0


class VectorDocument(BaseModel):
    """Document payload stored in a pluggable vector store adapter."""

    logical_node_id: str
    session_id: str
    branch_name: str
    text: str
    embedding: list[float]
    metadata: dict[str, Any] = Field(default_factory=dict)


class VectorSearchHit(BaseModel):
    """Dense similarity match returned by a vector store adapter."""

    logical_node_id: str
    score: float
    metadata: dict[str, Any] = Field(default_factory=dict)


class TurnIngestReceipt(BaseModel):
    """Immediate receipt returned by async turn ingestion (with read-your-writes pending ID)."""

    pending_id: str
    session_id: str
    branch_name: str
    status: str = "pending"


class TurnProcessingOutcome(BaseModel):
    """Final outcome once async valuation/contradiction/boundary pipeline finishes."""

    pending_id: str
    status: str  # "committed" | "held_contradiction" | "buffered_pending_boundary"
    commit_id: str | None = None
    held_commit: HeldCommit | None = None
    valuation: ValuationResult | None = None
    boundary: BoundaryShiftResult | None = None
    contradiction_report: ContradictionReport | None = None


class RetrievedCandidate(BaseModel):
    """Scored candidate from hybrid dense + BM25 + confidence-weighted retrieval."""

    logical_node_id: str
    dense_score: float
    bm25_score: float
    confidence: int
    weighted_score: float
    source: str  # "committed" | "pending_overlay" | "held_contradiction"
    selected_view: str  # "content" | "summary+facets" | "qa_pairs" | "dropped"
    rendered_text: str
    estimated_tokens: int
    included: bool
    reason: str


class ContextReconstructionResult(BaseModel):
    """Budgeted context reconstruction with per-item inclusion/drop explanations."""

    query: str
    route: QueryRoute
    token_budget: int
    total_tokens_used: int
    stopped_early: bool
    stop_reason: str | None = None
    included_items: list[RetrievedCandidate] = Field(default_factory=list)
    dropped_items: list[RetrievedCandidate] = Field(default_factory=list)
    held_conflicts: list[HeldCommit] = Field(default_factory=list)
    retrieval_latency_ms: float = 0.0

    @property
    def rendered_context(self) -> str:
        return "\n".join(item.rendered_text for item in self.included_items)


class ProvenanceMetrics(BaseModel):
    """Measured provenance overhead (tokens + latency) alongside net token savings."""

    session_id: str
    valuation_tokens: int = 0
    valuation_latency_ms: float = 0.0
    facet_extraction_tokens: int = 0
    facet_extraction_latency_ms: float = 0.0
    multiview_tokens: int = 0
    multiview_latency_ms: float = 0.0
    nli_tokens: int = 0
    nli_latency_ms: float = 0.0
    boundary_tokens: int = 0
    boundary_latency_ms: float = 0.0
    audit_tokens: int = 0
    audit_latency_ms: float = 0.0
    raw_history_tokens: int = 0
    reconstructed_context_tokens: int = 0

    @property
    def total_overhead_tokens(self) -> int:
        return (
            self.valuation_tokens
            + self.facet_extraction_tokens
            + self.multiview_tokens
            + self.nli_tokens
            + self.boundary_tokens
            + self.audit_tokens
        )

    @property
    def total_overhead_latency_ms(self) -> float:
        return round(
            self.valuation_latency_ms
            + self.facet_extraction_latency_ms
            + self.multiview_latency_ms
            + self.nli_latency_ms
            + self.boundary_latency_ms
            + self.audit_latency_ms,
            3,
        )

    @property
    def gross_token_savings(self) -> int:
        return self.raw_history_tokens - self.reconstructed_context_tokens

    @property
    def net_token_savings(self) -> int:
        return self.raw_history_tokens - self.reconstructed_context_tokens - self.total_overhead_tokens
