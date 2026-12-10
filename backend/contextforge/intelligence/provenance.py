"""Provenance overhead and net token savings tracker."""

from __future__ import annotations

from contextforge.intelligence.models import ProvenanceMetrics


class ProvenanceTracker:
    """Tracks token and latency overhead across valuation, facets, multiview, NLI, boundary, and audit."""

    def __init__(self) -> None:
        self._metrics: dict[str, ProvenanceMetrics] = {}

    def _for(self, session_id: str) -> ProvenanceMetrics:
        if session_id not in self._metrics:
            self._metrics[session_id] = ProvenanceMetrics(session_id=session_id)
        return self._metrics[session_id]

    def record_valuation(self, session_id: str, tokens: int, latency_ms: float) -> None:
        m = self._for(session_id)
        m.valuation_tokens += tokens
        m.valuation_latency_ms = round(m.valuation_latency_ms + latency_ms, 3)

    def record_facet_extraction(self, session_id: str, tokens: int, latency_ms: float) -> None:
        m = self._for(session_id)
        m.facet_extraction_tokens += tokens
        m.facet_extraction_latency_ms = round(m.facet_extraction_latency_ms + latency_ms, 3)

    def record_multiview(self, session_id: str, tokens: int, latency_ms: float) -> None:
        m = self._for(session_id)
        m.multiview_tokens += tokens
        m.multiview_latency_ms = round(m.multiview_latency_ms + latency_ms, 3)

    def record_nli(self, session_id: str, tokens: int, latency_ms: float) -> None:
        m = self._for(session_id)
        m.nli_tokens += tokens
        m.nli_latency_ms = round(m.nli_latency_ms + latency_ms, 3)

    def record_boundary(self, session_id: str, tokens: int, latency_ms: float) -> None:
        m = self._for(session_id)
        m.boundary_tokens += tokens
        m.boundary_latency_ms = round(m.boundary_latency_ms + latency_ms, 3)

    def record_audit(self, session_id: str, tokens: int, latency_ms: float) -> None:
        m = self._for(session_id)
        m.audit_tokens += tokens
        m.audit_latency_ms = round(m.audit_latency_ms + latency_ms, 3)

    def record_raw_turn(self, session_id: str, tokens: int) -> None:
        m = self._for(session_id)
        m.raw_history_tokens += tokens

    def record_reconstructed_context(self, session_id: str, tokens: int) -> None:
        m = self._for(session_id)
        m.reconstructed_context_tokens += tokens

    def get_metrics(self, session_id: str) -> ProvenanceMetrics:
        return self._for(session_id).model_copy(deep=True)
