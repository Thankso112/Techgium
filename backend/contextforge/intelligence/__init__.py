"""Part B Intelligence & Retrieval package exports."""

from contextforge.intelligence.boundary import ShiftBoundaryDetector
from contextforge.intelligence.contradiction import ContradictionChecker
from contextforge.intelligence.embeddings import (
    DeterministicHashEmbeddingProvider,
    SentenceTransformerEmbeddingProvider,
    cosine_similarity,
    estimate_tokens,
)
from contextforge.intelligence.engine import MemoryIntelligenceEngine
from contextforge.intelligence.facets import RuleBasedFacetExtractor
from contextforge.intelligence.models import (
    BoundaryShiftResult,
    ContextReconstructionResult,
    ContradictionDetail,
    ContradictionReport,
    FacetExtractionResult,
    HeldCommit,
    HeldCommitResolutionPolicy,
    MultiViewPayload,
    NLILabel,
    NLIResult,
    PendingWriteEntry,
    ProvenanceMetrics,
    QAPair,
    QueryRoute,
    RetrievedCandidate,
    TurnIngestReceipt,
    TurnProcessingOutcome,
    ValuationResult,
    VectorDocument,
    VectorSearchHit,
)
from contextforge.intelligence.multiview import RuleBasedMultiViewGenerator
from contextforge.intelligence.nli import DeBERTaNLIModel, MockNLIModel
from contextforge.intelligence.pending_overlay import PendingOverlayStore
from contextforge.intelligence.provenance import ProvenanceTracker
from contextforge.intelligence.retrieval import HybridRetriever, RuleBasedQueryRouter
from contextforge.intelligence.valuation import HybridValuationModel
from contextforge.intelligence.vector_stores import (
    ChromaVectorStoreAdapter,
    InMemoryVectorStoreAdapter,
    QdrantVectorStoreAdapter,
)

__all__ = [
    "BoundaryShiftResult",
    "ChromaVectorStoreAdapter",
    "ContextReconstructionResult",
    "ContradictionChecker",
    "ContradictionDetail",
    "ContradictionReport",
    "DeBERTaNLIModel",
    "DeterministicHashEmbeddingProvider",
    "FacetExtractionResult",
    "HeldCommit",
    "HeldCommitResolutionPolicy",
    "HybridRetriever",
    "HybridValuationModel",
    "InMemoryVectorStoreAdapter",
    "MemoryIntelligenceEngine",
    "MockNLIModel",
    "MultiViewPayload",
    "NLILabel",
    "NLIResult",
    "PendingOverlayStore",
    "PendingWriteEntry",
    "ProvenanceMetrics",
    "ProvenanceTracker",
    "QAPair",
    "QdrantVectorStoreAdapter",
    "QueryRoute",
    "RetrievedCandidate",
    "RuleBasedFacetExtractor",
    "RuleBasedMultiViewGenerator",
    "RuleBasedQueryRouter",
    "SentenceTransformerEmbeddingProvider",
    "ShiftBoundaryDetector",
    "TurnIngestReceipt",
    "TurnProcessingOutcome",
    "ValuationResult",
    "VectorDocument",
    "VectorSearchHit",
    "cosine_similarity",
    "estimate_tokens",
]
