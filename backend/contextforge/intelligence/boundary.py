"""Boundary detection for entity, time, location, and topic shifts."""

from __future__ import annotations

import re
import time
from collections.abc import Sequence

from contextforge.intelligence.embeddings import cosine_similarity, estimate_tokens
from contextforge.intelligence.interfaces import EmbeddingProvider
from contextforge.intelligence.models import BoundaryShiftResult

_ENTITY_RE = re.compile(r"\b([A-Z][a-zA-Z0-9_-]{2,}(?:\s+[A-Z][a-zA-Z0-9_-]{2,})*)\b")
_TIME_RE = re.compile(
    r"\b(\d{4}-\d{2}-\d{2}|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}|Q[1-4]\s*\d{4}|next\s+(?:week|month|quarter|year)|yesterday|tomorrow)\b",
    re.IGNORECASE,
)
_LOCATION_RE = re.compile(
    r"(?i:\b(?:in|at|to|from))\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\b"
)


class ShiftBoundaryDetector:
    """Triggers auto-commit when entity, time, location, or topic shifts occur."""

    def __init__(
        self,
        embedder: EmbeddingProvider,
        *,
        topic_similarity_threshold: float = 0.28,
    ) -> None:
        self.embedder = embedder
        self.topic_similarity_threshold = topic_similarity_threshold

    async def detect(
        self,
        incoming_text: str,
        recent_texts: Sequence[str],
    ) -> BoundaryShiftResult:
        started = time.perf_counter()
        if not recent_texts:
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
            reason = "initial_segment"
            return BoundaryShiftResult(
                should_commit=True,
                trigger_reason=reason,
                shift_types=["topic"],
                topic_label=reason,
                tokens_used=estimate_tokens(incoming_text),
                latency_ms=elapsed_ms,
            )

        prev_text = recent_texts[-1]
        shift_types: list[str] = []
        reason_parts: list[str] = []

        # 1. Location shift
        prev_locs = set(_LOCATION_RE.findall(prev_text))
        curr_locs = set(_LOCATION_RE.findall(incoming_text))
        if curr_locs and prev_locs and curr_locs.isdisjoint(prev_locs):
            shift_types.append("location")
            reason_parts.append(
                f"location_shift:{min(prev_locs)}->{min(curr_locs)}"
            )

        # 2. Time shift
        prev_times = {t.lower() for t in _TIME_RE.findall(prev_text)}
        curr_times = {t.lower() for t in _TIME_RE.findall(incoming_text)}
        if curr_times and prev_times and curr_times.isdisjoint(prev_times):
            shift_types.append("time")
            reason_parts.append(
                f"time_shift:{min(prev_times)}->{min(curr_times)}"
            )

        # 3. Entity shift (ignoring sentence-initial common starters)
        ignore = {"The", "This", "That", "User", "Agent", "Please", "Note", "When", "What"}
        prev_ents = {e for e in _ENTITY_RE.findall(prev_text) if e not in ignore} - prev_locs
        curr_ents = {e for e in _ENTITY_RE.findall(incoming_text) if e not in ignore} - curr_locs
        if curr_ents and prev_ents and curr_ents.isdisjoint(prev_ents):
            shift_types.append("entity")
            reason_parts.append(
                f"entity_shift:{min(prev_ents)}->{min(curr_ents)}"
            )

        # 4. Topic shift via embedding cosine drop
        vecs = await self.embedder.embed([prev_text, incoming_text])
        sim = cosine_similarity(vecs[0], vecs[1])
        if sim < self.topic_similarity_threshold:
            shift_types.append("topic")
            reason_parts.append(f"topic_shift:sim={sim:.2f}")

        should_commit = len(shift_types) > 0
        trigger_reason = ";".join(reason_parts) if reason_parts else None
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)

        return BoundaryShiftResult(
            should_commit=should_commit,
            trigger_reason=trigger_reason,
            shift_types=shift_types,
            topic_label=trigger_reason,
            tokens_used=estimate_tokens(incoming_text) + estimate_tokens(prev_text),
            latency_ms=elapsed_ms,
        )
