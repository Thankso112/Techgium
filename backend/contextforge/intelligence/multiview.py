"""Multi-view node representation generator (facets, precomputed QA pairs, summary)."""

from __future__ import annotations

import time
from typing import Any

from contextforge.domain.enums import MemoryTier
from contextforge.intelligence.embeddings import estimate_tokens
from contextforge.intelligence.models import MultiViewPayload, QAPair


class RuleBasedMultiViewGenerator:
    """Produces facets, answerable QA pairs, and summary for non-archived nodes."""

    def __init__(self, summary_max_chars: int = 240) -> None:
        self.summary_max_chars = summary_max_chars

    async def generate(
        self,
        content: str,
        facets: dict[str, Any],
        tier: MemoryTier,
    ) -> MultiViewPayload:
        started = time.perf_counter()
        if tier == MemoryTier.ARCHIVE:
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
            return MultiViewPayload(
                facets=facets,
                qa_pairs=[],
                summary=content[:80],
                tokens_used=0,
                latency_ms=elapsed_ms,
            )

        clean_content = " ".join(content.strip().split())
        if len(clean_content) > self.summary_max_chars:
            summary = clean_content[: self.summary_max_chars - 3] + "..."
        else:
            summary = clean_content

        qa_pairs: list[QAPair] = []
        if "budget" in facets:
            qa_pairs.append(
                QAPair(
                    question="What is the budget constraint?",
                    answer=f"The budget is {facets['budget']}.",
                )
            )
        if "reply_language" in facets:
            qa_pairs.append(
                QAPair(
                    question="What reply language is required?",
                    answer=f"Reply in {facets['reply_language']}.",
                )
            )
        if "deadlines" in facets:
            qa_pairs.append(
                QAPair(
                    question="What is the deadline?",
                    answer=f"Due by {facets['deadlines']}.",
                )
            )
        if "constraints" in facets:
            cons = facets["constraints"]
            ans = "; ".join(cons) if isinstance(cons, list) else str(cons)
            qa_pairs.append(
                QAPair(
                    question="What operational constraints apply?",
                    answer=ans,
                )
            )
        for key, val in sorted(facets.items()):
            if key in {"budget", "reply_language", "deadlines", "constraints"}:
                continue
            qa_pairs.append(
                QAPair(
                    question=f"What is the value of '{key}'?",
                    answer=str(val),
                )
            )

        if not qa_pairs and clean_content:
            qa_pairs.append(
                QAPair(
                    question=f"What did the context record about '{clean_content[:48]}'?",
                    answer=clean_content,
                )
            )

        tokens_used = estimate_tokens(summary) + sum(
            estimate_tokens(q.question) + estimate_tokens(q.answer) for q in qa_pairs
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
        return MultiViewPayload(
            facets=facets,
            qa_pairs=qa_pairs,
            summary=summary,
            tokens_used=tokens_used,
            latency_ms=elapsed_ms,
        )
