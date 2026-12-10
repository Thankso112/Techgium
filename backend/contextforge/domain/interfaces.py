"""Swappable abstract interfaces for Part A (storage/crypto/summarizer) and Parts B/C hooks."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from contextforge.domain.enums import MemoryTier
from contextforge.domain.models import MemoryNode


@dataclass(frozen=True)
class EncryptedPayload:
    """Ciphertext + nonce + cryptographic SHA-256 digest of the plaintext."""

    ciphertext: bytes
    nonce: bytes
    plaintext_hash: str


@runtime_checkable
class CryptoProvider(Protocol):
    """Per-node encryption & crypto-shredding key provider."""

    def generate_key(self) -> bytes:
        """Generate a new per-node symmetric encryption key."""
        ...

    def encrypt(self, key: bytes, plaintext: str, associated_data: bytes = b"") -> EncryptedPayload:
        """Encrypt UTF-8 plaintext with authenticated encryption."""
        ...

    def decrypt(self, key: bytes, ciphertext: bytes, nonce: bytes, associated_data: bytes = b"") -> str:
        """Decrypt ciphertext back into UTF-8 plaintext."""
        ...

    def hash_text(self, text: str) -> str:
        """Compute deterministic SHA-256 hex digest for auditability."""
        ...


@runtime_checkable
class HierarchySummarizer(Protocol):
    """Generates or updates a node's summary from its own content and child summaries."""

    async def summarize_node(
        self,
        node_content: str,
        node_facets: dict[str, Any],
        child_nodes: Sequence[MemoryNode],
    ) -> str:
        """Return an updated natural-language summary for the target node."""
        ...


# --- Extension interfaces reserved for Part B (Intelligence) and Part C (Privacy) ---


@runtime_checkable
class ValuationEngine(Protocol):
    """Part B hook: scores novelty, goal relevance, and recommends tier decisions."""

    async def evaluate(
        self,
        content: str,
        goal_context: str | None = None,
        existing_nodes: Sequence[MemoryNode] = (),
    ) -> tuple[MemoryTier, int, str]:
        """Return (recommended_tier, confidence_0_to_100, rationale)."""
        ...


@runtime_checkable
class FacetExtractor(Protocol):
    """Part B hook: extracts structured key-value facets from conversational turns."""

    async def extract(self, text: str) -> dict[str, Any]:
        """Return structured facet dictionary."""
        ...


@runtime_checkable
class PIIDetector(Protocol):
    """Part C hook: detects PII spans/tags before persistence or selective purge."""

    async def detect(self, text: str) -> list[dict[str, Any]]:
        """Return detected PII entities."""
        ...
