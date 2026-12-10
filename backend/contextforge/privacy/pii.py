"""Hybrid Regex + NER PII detection and tagging."""

from __future__ import annotations

import re
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field


class PIISpan(BaseModel):
    """Tagged PII occurrence inside memory text or facets."""

    entity_type: str
    text: str
    start: int
    end: int
    source: str  # "regex" | "ner"


class PIIScanItem(BaseModel):
    """PII scan summary for a single memory node."""

    logical_node_id: str
    spans: list[PIISpan] = Field(default_factory=list)
    pii_tags: list[str] = Field(default_factory=list)


@runtime_checkable
class NERBackend(Protocol):
    """Swappable Named Entity Recognition backend for person/org/location PII."""

    async def extract_entities(self, text: str) -> list[PIISpan]: ...


class HeuristicNERBackend:
    """Zero-dependency contextual NER tagger for PERSON, ORG, and LOCATION entities."""

    _PERSON_CTX_RE = re.compile(
        r"\b(?:Mr\.|Mrs\.|Ms\.|Dr\.|Prof\.|name\s+is|contact|patient|customer|client)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})\b"
    )
    _ORG_CTX_RE = re.compile(
        r"\b([A-Z][A-Za-z0-9&_-]+\s+(?:Inc\.?|Corp\.?|LLC|Ltd\.?|Bank|Hospital|University|Labs))(?!\w)"
    )
    _ADDR_CTX_RE = re.compile(
        r"\b(\d{1,5}\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*\s+(?:Street|St|Avenue|Ave|Road|Rd|Lane|Ln|Blvd|Drive|Dr))\b"
    )

    async def extract_entities(self, text: str) -> list[PIISpan]:
        spans: list[PIISpan] = []
        for pattern, etype in (
            (self._PERSON_CTX_RE, "PERSON"),
            (self._ORG_CTX_RE, "ORG"),
            (self._ADDR_CTX_RE, "ADDRESS"),
        ):
            for match in pattern.finditer(text):
                val = match.group(1)
                spans.append(
                    PIISpan(
                        entity_type=etype,
                        text=val,
                        start=match.start(1),
                        end=match.end(1),
                        source="ner",
                    )
                )
        return spans


class HybridPIIDetector:
    """Combines deterministic Regex rules with a swappable NER backend."""

    _REGEX_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
        ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
        ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
        (
            "CREDIT_CARD",
            re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b"),
        ),
        (
            "PHONE",
            re.compile(r"(?<!\d)(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{3}\)?[-.\s]?)\d{3}[-.\s]?\d{4}(?!\d)"),
        ),
        (
            # Indian mobile numbers: optional +91/0 prefix, then 10 digits starting 6-9 (e.g. 98765 43210).
            "PHONE",
            re.compile(r"(?<!\d)(?:(?:\+?91|0)[-.\s]?)?[6-9]\d{4}[-.\s]?\d{5}(?!\d)"),
        ),
        (
            "API_SECRET",
            re.compile(r"\b(?:sk-[A-Za-z0-9]{12,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,})\b"),
        ),
        (
            "IP_ADDRESS",
            re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\.){3}(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\b"),
        ),
    )

    def __init__(self, ner_backend: NERBackend | None = None) -> None:
        self.ner_backend: NERBackend = ner_backend or HeuristicNERBackend()

    async def detect(self, text: str) -> list[dict[str, Any]]:
        """Part A/C protocol-compatible detection returning dicts."""
        spans = await self.tag_spans(text)
        return [s.model_dump() for s in spans]

    async def tag_spans(self, text: str) -> list[PIISpan]:
        spans: list[PIISpan] = []
        seen_ranges: set[tuple[int, int]] = set()
        for etype, pattern in self._REGEX_RULES:
            for match in pattern.finditer(text):
                rng = (match.start(), match.end())
                seen_ranges.add(rng)
                spans.append(
                    PIISpan(
                        entity_type=etype,
                        text=match.group(0),
                        start=match.start(),
                        end=match.end(),
                        source="regex",
                    )
                )

        ner_spans = await self.ner_backend.extract_entities(text)
        for ns in ner_spans:
            if (ns.start, ns.end) not in seen_ranges:
                spans.append(ns)
        spans.sort(key=lambda s: s.start)
        return spans
