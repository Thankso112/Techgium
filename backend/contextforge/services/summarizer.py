"""Hierarchy summary recomputation strategies."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from contextforge.domain.enums import NodeStatus
from contextforge.domain.models import MemoryNode


class DeterministicHierarchySummarizer:
    """Default Part A summarizer: builds concise deterministic summaries over node + children.

    Designed to be swapped in Part B with an LLM-backed summarizer implementing HierarchySummarizer.
    """

    def __init__(self, max_chars: int = 400) -> None:
        self.max_chars = max_chars

    async def summarize_node(
        self,
        node_content: str,
        node_facets: dict[str, Any],
        child_nodes: Sequence[MemoryNode],
    ) -> str:
        parts: list[str] = []
        base = node_content.strip()
        if base:
            parts.append(base)
        if node_facets:
            facet_str = ", ".join(f"{k}={v}" for k, v in sorted(node_facets.items()))
            parts.append(f"[{facet_str}]")

        active_children = [
            c for c in child_nodes if c.status != NodeStatus.TOMBSTONED
        ]
        if active_children:
            child_snippets = []
            for child in sorted(active_children, key=lambda c: c.id):
                snippet = (child.summary or child.content).strip()
                if snippet:
                    child_snippets.append(f"{child.id}: {snippet}")
            if child_snippets:
                parts.append("Children -> " + " | ".join(child_snippets))

        combined = " ; ".join(parts)
        if len(combined) > self.max_chars:
            return combined[: self.max_chars - 3] + "..."
        return combined
