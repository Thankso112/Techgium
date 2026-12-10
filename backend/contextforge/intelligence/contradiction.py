"""Two-stage contradiction detection: deterministic facets first, DeBERTa-v3 NLI for free-text."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from contextforge.domain.enums import NodeStatus
from contextforge.domain.models import MemoryNode
from contextforge.intelligence.embeddings import estimate_tokens
from contextforge.intelligence.interfaces import NLIModel
from contextforge.intelligence.models import (
    ContradictionDetail,
    ContradictionReport,
    NLILabel,
)


def _is_numeric(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _normalize_scalar(val: Any) -> str:
    return str(val).strip().lower()


class ContradictionChecker:
    """Checks structured facets deterministically first; delegates only free-text checks to NLI."""

    def __init__(
        self,
        nli_model: NLIModel,
        *,
        nli_contradiction_threshold: float = 0.60,
        max_nli_candidates: int = 5,
    ) -> None:
        self.nli_model = nli_model
        self.nli_contradiction_threshold = nli_contradiction_threshold
        self.max_nli_candidates = max_nli_candidates

    async def check(
        self,
        incoming_text: str,
        incoming_facets: dict[str, Any],
        existing_nodes: Sequence[MemoryNode],
    ) -> ContradictionReport:
        active_nodes = [n for n in existing_nodes if n.status != NodeStatus.TOMBSTONED]
        details: list[ContradictionDetail] = []

        # Stage 1: Deterministic facet checks (numeric & entity comparison)
        for node in active_nodes:
            if not incoming_facets or not node.facets:
                continue
            shared_keys = set(incoming_facets.keys()) & set(node.facets.keys())
            for key in sorted(shared_keys):
                existing_val = node.facets[key]
                incoming_val = incoming_facets[key]

                if key == "constraints":
                    # Check explicit negations across constraint lists
                    conflict_msg = self._check_constraint_conflict(existing_val, incoming_val)
                    if conflict_msg:
                        details.append(
                            ContradictionDetail(
                                existing_node_id=node.id,
                                kind="deterministic_facet",
                                facet_key=key,
                                existing_value=existing_val,
                                incoming_value=incoming_val,
                                reason=conflict_msg,
                            )
                        )
                    continue

                if _is_numeric(existing_val) and _is_numeric(incoming_val):
                    if float(existing_val) != float(incoming_val):
                        details.append(
                            ContradictionDetail(
                                existing_node_id=node.id,
                                kind="deterministic_facet",
                                facet_key=key,
                                existing_value=existing_val,
                                incoming_value=incoming_val,
                                reason=(
                                    f"Deterministic numeric mismatch on '{key}': "
                                    f"existing={existing_val} vs incoming={incoming_val}"
                                ),
                            )
                        )
                elif isinstance(existing_val, list) or isinstance(incoming_val, list):
                    e_set = {
                        _normalize_scalar(x)
                        for x in (existing_val if isinstance(existing_val, list) else [existing_val])
                    }
                    i_set = {
                        _normalize_scalar(x)
                        for x in (incoming_val if isinstance(incoming_val, list) else [incoming_val])
                    }
                    if e_set != i_set:
                        details.append(
                            ContradictionDetail(
                                existing_node_id=node.id,
                                kind="deterministic_facet",
                                facet_key=key,
                                existing_value=existing_val,
                                incoming_value=incoming_val,
                                reason=(
                                    f"Deterministic entity/list mismatch on '{key}': "
                                    f"existing={existing_val} vs incoming={incoming_val}"
                                ),
                            )
                        )
                else:
                    if _normalize_scalar(existing_val) != _normalize_scalar(incoming_val):
                        details.append(
                            ContradictionDetail(
                                existing_node_id=node.id,
                                kind="deterministic_facet",
                                facet_key=key,
                                existing_value=existing_val,
                                incoming_value=incoming_val,
                                reason=(
                                    f"Deterministic entity mismatch on '{key}': "
                                    f"existing={existing_val!r} vs incoming={incoming_val!r}"
                                ),
                            )
                        )

        # Deterministic check takes priority: never invoke NLI if facets already caught a contradiction
        if details:
            return ContradictionReport(
                has_contradiction=True,
                used_nli=False,
                contradictions=details,
            )

        # Stage 2: Zero-shot NLI for free-text statements only
        if not incoming_text.strip() or not active_nodes:
            return ContradictionReport(has_contradiction=False, used_nli=False)

        candidates = self._select_freetext_candidates(incoming_text, active_nodes)
        if not candidates:
            return ContradictionReport(has_contradiction=False, used_nli=False)

        nli_latency = 0.0
        nli_tokens = 0
        for node in candidates:
            nli_res = await self.nli_model.infer(node.content, incoming_text)
            nli_latency += nli_res.latency_ms
            nli_tokens += estimate_tokens(node.content) + estimate_tokens(incoming_text)
            if (
                nli_res.label == NLILabel.CONTRADICTION
                and nli_res.contradiction_score >= self.nli_contradiction_threshold
            ):
                details.append(
                    ContradictionDetail(
                        existing_node_id=node.id,
                        kind="nli_freetext",
                        facet_key=None,
                        existing_value=node.content,
                        incoming_value=incoming_text,
                        nli_score=nli_res.contradiction_score,
                        reason=(
                            f"NLI contradiction detected against node '{node.id}' "
                            f"(score={nli_res.contradiction_score:.2f})"
                        ),
                    )
                )

        return ContradictionReport(
            has_contradiction=len(details) > 0,
            used_nli=True,
            nli_latency_ms=round(nli_latency, 3),
            nli_tokens_used=nli_tokens,
            contradictions=details,
        )

    def _check_constraint_conflict(self, existing: Any, incoming: Any) -> str | None:
        e_items = existing if isinstance(existing, list) else [existing]
        i_items = incoming if isinstance(incoming, list) else [incoming]
        for e in e_items:
            es = _normalize_scalar(e)
            for i in i_items:
                is_ = _normalize_scalar(i)
                if es == is_:
                    continue
                if ("must " in es and "never " in is_) or ("never " in es and "must " in is_):
                    return f"Conflicting constraints: '{e}' vs '{i}'"
                if ("always " in es and ("never " in is_ or "do not " in is_)) or (
                    ("never " in es or "do not " in es) and "always " in is_
                ):
                    return f"Conflicting constraints: '{e}' vs '{i}'"
        return None

    def _select_freetext_candidates(
        self, incoming_text: str, nodes: Sequence[MemoryNode]
    ) -> list[MemoryNode]:
        incoming_words = {w for w in incoming_text.lower().split() if len(w) > 2}
        scored: list[tuple[int, MemoryNode]] = []
        for node in nodes:
            node_words = {w for w in node.content.lower().split() if len(w) > 2}
            overlap = len(incoming_words & node_words)
            scored.append((overlap, node))
        scored.sort(key=lambda item: item[0], reverse=True)
        # Prioritize overlapping free-text nodes, falling back to recent active nodes if needed
        top = [n for ov, n in scored if ov > 0][: self.max_nli_candidates]
        if not top:
            top = [n for _, n in scored[: min(2, self.max_nli_candidates)]]
        return top
