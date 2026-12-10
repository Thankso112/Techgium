"""Orchestrator tying Part A DAG store to Part B intelligence, pending overlay, and retrieval."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections import defaultdict
from typing import Any

from contextforge.domain.enums import (
    AuditDecision,
    MemoryTier,
    NodeStatus,
    TrustLevel,
)
from contextforge.domain.models import (
    Commit,
    MemoryNode,
    MemoryNodeCreate,
    MemoryNodeUpdate,
    RetentionPolicy,
)
from contextforge.intelligence.boundary import ShiftBoundaryDetector
from contextforge.intelligence.contradiction import ContradictionChecker
from contextforge.intelligence.embeddings import (
    DeterministicHashEmbeddingProvider,
    estimate_tokens,
)
from contextforge.intelligence.facets import RuleBasedFacetExtractor
from contextforge.intelligence.interfaces import (
    BoundaryDetectorProtocol,
    EmbeddingProvider,
    IntelligenceFacetExtractor,
    MultiViewGenerator,
    NLIModel,
    QueryRouterProtocol,
    ValuationModel,
    VectorStoreAdapter,
)
from contextforge.intelligence.models import (
    ContextReconstructionResult,
    HeldCommit,
    HeldCommitResolutionPolicy,
    ProvenanceMetrics,
    QueryRoute,
    TurnIngestReceipt,
    TurnProcessingOutcome,
    VectorDocument,
)
from contextforge.intelligence.multiview import RuleBasedMultiViewGenerator
from contextforge.intelligence.nli import MockNLIModel
from contextforge.intelligence.pending_overlay import PendingOverlayStore
from contextforge.intelligence.provenance import ProvenanceTracker
from contextforge.intelligence.retrieval import HybridRetriever, RuleBasedQueryRouter
from contextforge.intelligence.valuation import HybridValuationModel
from contextforge.intelligence.vector_stores import InMemoryVectorStoreAdapter
from contextforge.services.dag_store import ContextForgeStore, NotFoundError


class MemoryIntelligenceEngine:
    """High-level Part B intelligence & retrieval coordinator over Part A ContextForgeStore."""

    def __init__(
        self,
        store: ContextForgeStore,
        *,
        embedder: EmbeddingProvider | None = None,
        nli_model: NLIModel | None = None,
        facet_extractor: IntelligenceFacetExtractor | None = None,
        valuation_model: ValuationModel | None = None,
        multiview_generator: MultiViewGenerator | None = None,
        boundary_detector: BoundaryDetectorProtocol | None = None,
        vector_store: VectorStoreAdapter | None = None,
        query_router: QueryRouterProtocol | None = None,
        provenance: ProvenanceTracker | None = None,
        overlay: PendingOverlayStore | None = None,
        auto_commit_on_boundary_only: bool = False,
    ) -> None:
        self.store = store
        self.embedder: EmbeddingProvider = embedder or DeterministicHashEmbeddingProvider()
        self.nli_model: NLIModel = nli_model or MockNLIModel()
        self.facet_extractor: IntelligenceFacetExtractor = (
            facet_extractor or RuleBasedFacetExtractor()
        )
        self.valuation_model: ValuationModel = valuation_model or HybridValuationModel(
            self.embedder
        )
        self.multiview_generator: MultiViewGenerator = (
            multiview_generator or RuleBasedMultiViewGenerator()
        )
        self.boundary_detector: BoundaryDetectorProtocol = (
            boundary_detector or ShiftBoundaryDetector(self.embedder)
        )
        self.vector_store: VectorStoreAdapter = vector_store or InMemoryVectorStoreAdapter()
        self.query_router: QueryRouterProtocol = query_router or RuleBasedQueryRouter()
        self.provenance = provenance or ProvenanceTracker()
        self.overlay = overlay or PendingOverlayStore()
        self.contradiction_checker = ContradictionChecker(self.nli_model)
        self.retriever = HybridRetriever(
            embedder=self.embedder,
            vector_store=self.vector_store,
            router=self.query_router,  # type: ignore[arg-type]
        )
        self.auto_commit_on_boundary_only = auto_commit_on_boundary_only

        self._goals: dict[str, str] = {}
        self._tasks: dict[tuple[str, str], list[asyncio.Task[TurnProcessingOutcome]]] = defaultdict(list)

    def set_goal(self, session_id: str, goal_text: str) -> None:
        """Set active task/goal text used for goal-relevance scoring."""
        self._goals[session_id] = goal_text

    async def ingest_turn_async(
        self,
        session_id: str,
        text: str,
        *,
        branch_name: str | None = None,
        author: str = "agent",
        source_link: str | None = None,
        trust_level: TrustLevel = TrustLevel.USER,
        explicit_facets: dict[str, Any] | None = None,
        parent_node_id: str | None = None,
        retention_policy: RetentionPolicy | None = None,
        force_commit: bool = False,
    ) -> TurnIngestReceipt:
        """Queue asynchronous turn ingestion while immediately exposing it via the pending overlay."""
        sess = await self.store.get_session(session_id)
        target_branch = branch_name or sess.active_branch

        is_untrusted = trust_level in (TrustLevel.EXTERNAL, TrustLevel.TOOL)
        draft_id = f"node_{uuid.uuid4().hex[:12]}"
        draft = MemoryNodeCreate(
            id=draft_id,
            parent_node_id=parent_node_id,
            content=text,
            summary=text[:180],
            tier=MemoryTier.SUMMARIZE if is_untrusted else MemoryTier.KEEP,
            facets=dict(explicit_facets or {}),
            confidence=75,
            source_link=source_link,
            trust_level=trust_level,
            retention_policy=retention_policy or RetentionPolicy(),
            status=NodeStatus.QUARANTINED if is_untrusted else NodeStatus.PENDING,
        )
        pending_entry = self.overlay.add_inflight(
            session_id=session_id,
            branch_name=target_branch,
            node_draft=draft,
            author=author,
        )

        task = asyncio.create_task(
            self._process_turn(
                pending_id=pending_entry.pending_id,
                session_id=session_id,
                branch_name=target_branch,
                draft_id=draft_id,
                text=text,
                author=author,
                source_link=source_link,
                trust_level=trust_level,
                explicit_facets=explicit_facets or {},
                parent_node_id=parent_node_id,
                retention_policy=retention_policy or RetentionPolicy(),
                force_commit=force_commit,
            )
        )
        self._tasks[(session_id, target_branch)].append(task)
        return TurnIngestReceipt(
            pending_id=pending_entry.pending_id,
            session_id=session_id,
            branch_name=target_branch,
            status="pending",
        )

    async def await_pending(
        self,
        session_id: str,
        *,
        branch_name: str | None = None,
    ) -> list[TurnProcessingOutcome]:
        """Wait for all in-flight async turn ingestion tasks on the branch to finish."""
        sess = await self.store.get_session(session_id)
        target_branch = branch_name or sess.active_branch
        key = (session_id, target_branch)
        tasks = list(self._tasks.get(key, []))
        if not tasks:
            return []
        outcomes = await asyncio.gather(*tasks)
        self._tasks[key] = [t for t in self._tasks[key] if not t.done()]
        return list(outcomes)

    async def read_visible_nodes(
        self,
        session_id: str,
        *,
        branch_name: str | None = None,
    ) -> list[MemoryNode]:
        """Read subtree-isolated committed nodes plus this branch's read-your-writes pending overlay."""
        sess = await self.store.get_session(session_id)
        target_branch = branch_name or sess.active_branch
        committed = await self.store.list_nodes(session_id, branch_name=target_branch)
        committed_ids = {n.id for n in committed}

        pending = self.overlay.list_inflight(session_id, target_branch)
        overlay_nodes: list[MemoryNode] = []
        for entry in pending:
            d = entry.node_draft
            nid = d.id or entry.pending_id
            if nid in committed_ids:
                continue
            overlay_nodes.append(
                MemoryNode(
                    id=nid,
                    version_id=entry.pending_id,
                    session_id=session_id,
                    parent_node_id=d.parent_node_id,
                    content=d.content,
                    summary=d.summary,
                    tier=d.tier,
                    facets=d.facets,
                    confidence=d.confidence,
                    source_link=d.source_link,
                    trust_level=d.trust_level,
                    retention_policy=d.retention_policy,
                    status=NodeStatus.PENDING,
                    content_hash=self.store.crypto.hash_text(d.content),
                    facets_hash=self.store.crypto.hash_text(str(d.facets)),
                    summary_hash=None,
                    extra_views=d.extra_views,
                    created_at=entry.created_at,
                    created_by_commit_id="pending_overlay",
                )
            )
        return committed + overlay_nodes

    async def list_held_commits(
        self,
        session_id: str,
        *,
        branch_name: str | None = None,
    ) -> list[HeldCommit]:
        """List contradicting commits held as pending for user policy resolution."""
        sess = await self.store.get_session(session_id)
        target_branch = branch_name or sess.active_branch
        return self.overlay.list_held(session_id, target_branch)

    async def resolve_held_commit(
        self,
        session_id: str,
        held_id: str,
        *,
        branch_name: str | None = None,
        policy: HeldCommitResolutionPolicy = HeldCommitResolutionPolicy.KEEP_EXISTING,
        merged_facets: dict[str, Any] | None = None,
        merged_content: str | None = None,
        actor: str = "user",
        rationale: str = "User resolved held contradiction",
    ) -> Commit | None:
        """Apply user policy to a held contradicting commit."""
        sess = await self.store.get_session(session_id)
        target_branch = branch_name or sess.active_branch
        held = self.overlay.get_held(session_id, target_branch, held_id)
        if held is None:
            raise NotFoundError(f"Held commit '{held_id}' not found on branch '{target_branch}'")

        if policy == HeldCommitResolutionPolicy.KEEP_EXISTING:
            self.overlay.mark_held_resolved(session_id, target_branch, held_id, "rejected_keep_existing")
            await self.store.log_audit_event(
                session_id,
                actor=actor,
                action="HELD_COMMIT_REJECTED",
                decision=AuditDecision.RESOLVED,
                rationale=rationale,
                branch_name=target_branch,
                metadata={"held_id": held_id, "policy": policy.value},
            )
            return None

        target_node_ids = [c.existing_node_id for c in held.contradiction_report.contradictions]
        primary_existing_id = target_node_ids[0] if target_node_ids else None

        if policy == HeldCommitResolutionPolicy.ACCEPT_NEW and primary_existing_id is not None:
            existing = await self.store.get_node(
                session_id, primary_existing_id, branch_name=target_branch
            )
            merged = {**existing.facets, **held.proposed_node.facets}
            views = await self.multiview_generator.generate(
                held.incoming_text, merged, held.proposed_node.tier
            )
            cmt = await self.store.commit(
                session_id,
                branch_name=target_branch,
                updates={
                    primary_existing_id: MemoryNodeUpdate(
                        content=held.incoming_text,
                        summary=views.summary,
                        facets=merged,
                        confidence=held.proposed_node.confidence,
                        extra_views={"qa_pairs": [q.model_dump() for q in views.qa_pairs]},
                    )
                },
                topic_label=held.topic_label or "contradiction_resolved",
                trigger_reason="held_commit_accepted",
                author=actor,
                rationale=rationale,
            )
            updated_node = await self.store.get_node(
                session_id, primary_existing_id, branch_name=target_branch
            )
            await self._index_node(session_id, target_branch, updated_node)
            self.overlay.mark_held_resolved(session_id, target_branch, held_id, "accepted_new")
            return cmt

        if policy == HeldCommitResolutionPolicy.MERGE_MANUAL and primary_existing_id is not None:
            existing = await self.store.get_node(
                session_id, primary_existing_id, branch_name=target_branch
            )
            final_content = merged_content if merged_content is not None else existing.content
            final_facets = merged_facets if merged_facets is not None else {
                **existing.facets,
                **held.proposed_node.facets,
            }
            views = await self.multiview_generator.generate(
                final_content, final_facets, existing.tier
            )
            cmt = await self.store.commit(
                session_id,
                branch_name=target_branch,
                updates={
                    primary_existing_id: MemoryNodeUpdate(
                        content=final_content,
                        summary=views.summary,
                        facets=final_facets,
                        extra_views={"qa_pairs": [q.model_dump() for q in views.qa_pairs]},
                    )
                },
                topic_label="contradiction_merged_manual",
                trigger_reason="held_commit_merged_manual",
                author=actor,
                rationale=rationale,
            )
            updated_node = await self.store.get_node(
                session_id, primary_existing_id, branch_name=target_branch
            )
            await self._index_node(session_id, target_branch, updated_node)
            self.overlay.mark_held_resolved(session_id, target_branch, held_id, "merged_manual")
            return cmt

        # Fallback: add as new node if no specific existing target
        cmt = await self.store.commit(
            session_id,
            branch_name=target_branch,
            adds=[held.proposed_node.model_copy(update={"status": NodeStatus.ACTIVE})],
            topic_label=held.topic_label or "contradiction_accepted",
            trigger_reason="held_commit_accepted",
            author=actor,
            rationale=rationale,
        )
        added_id = cmt.node_deltas[0].logical_node_id
        added_node = await self.store.get_node(session_id, added_id, branch_name=target_branch)
        await self._index_node(session_id, target_branch, added_node)
        self.overlay.mark_held_resolved(session_id, target_branch, held_id, "accepted_new")
        return cmt

    async def retrieve_and_reconstruct(
        self,
        session_id: str,
        query: str,
        *,
        branch_name: str | None = None,
        token_budget: int = 800,
        route_override: QueryRoute | None = None,
        enable_adaptive_stopping: bool = True,
    ) -> ContextReconstructionResult:
        """Run routed hybrid dense + BM25 retrieval with adaptive stopping and budget control."""
        sess = await self.store.get_session(session_id)
        target_branch = branch_name or sess.active_branch
        resolved_route = route_override or self.query_router.route(query)
        exclude_tiers = (
            {MemoryTier.ARCHIVE} if resolved_route == QueryRoute.PRECISION_PRIORITY else None
        )

        committed = await self.store.list_nodes(
            session_id, branch_name=target_branch, exclude_tiers=exclude_tiers
        )
        pending = self.overlay.list_inflight(session_id, target_branch)
        held = self.overlay.list_held(session_id, target_branch)

        result = await self.retriever.retrieve_and_reconstruct(
            session_id,
            target_branch,
            query,
            committed_nodes=committed,
            pending_entries=pending,
            held_commits=held,
            token_budget=token_budget,
            route_override=resolved_route,
            enable_adaptive_stopping=enable_adaptive_stopping,
        )
        self.provenance.record_reconstructed_context(session_id, result.total_tokens_used)
        return result

    def get_provenance_metrics(self, session_id: str) -> ProvenanceMetrics:
        """Return accumulated valuation/audit overhead tokens + latency and net token savings."""
        return self.provenance.get_metrics(session_id)

    # ------------------------------------------------------------------
    # Internal pipeline
    # ------------------------------------------------------------------

    async def _process_turn(
        self,
        *,
        pending_id: str,
        session_id: str,
        branch_name: str,
        draft_id: str,
        text: str,
        author: str,
        source_link: str | None,
        trust_level: TrustLevel,
        explicit_facets: dict[str, Any],
        parent_node_id: str | None,
        retention_policy: RetentionPolicy,
        force_commit: bool,
    ) -> TurnProcessingOutcome:
        try:
            self.provenance.record_raw_turn(session_id, estimate_tokens(text))

            # 1. Extract structured facets
            facet_res = await self.facet_extractor.extract_facets(text)
            self.provenance.record_facet_extraction(
                session_id, facet_res.tokens_used, facet_res.latency_ms
            )
            merged_facets = {**facet_res.facets, **explicit_facets}

            # 2. Fetch active branch committed memories (subtree isolated)
            existing_nodes = await self.store.list_nodes(session_id, branch_name=branch_name)

            # 3. Deterministic facet check first -> NLI free-text only
            contradiction_report = await self.contradiction_checker.check(
                text, merged_facets, existing_nodes
            )
            if contradiction_report.used_nli:
                self.provenance.record_nli(
                    session_id,
                    contradiction_report.nli_tokens_used,
                    contradiction_report.nli_latency_ms,
                )

            if contradiction_report.has_contradiction:
                proposed = MemoryNodeCreate(
                    id=draft_id,
                    parent_node_id=parent_node_id,
                    content=text,
                    summary=text[:180],
                    tier=MemoryTier.KEEP,
                    facets=merged_facets,
                    confidence=80,
                    source_link=source_link,
                    trust_level=trust_level,
                    retention_policy=retention_policy,
                    status=NodeStatus.PENDING,
                )
                held = HeldCommit(
                    held_id=f"held_{uuid.uuid4().hex[:12]}",
                    session_id=session_id,
                    branch_name=branch_name,
                    incoming_text=text,
                    proposed_node=proposed,
                    contradiction_report=contradiction_report,
                    author=author,
                    topic_label="contradiction_held",
                    trigger_reason="contradiction_detected",
                )
                self.overlay.add_held(held)
                self.overlay.remove_inflight(session_id, branch_name, pending_id)

                audit_t0 = time.perf_counter()
                await self.store.log_audit_event(
                    session_id,
                    actor=author,
                    action="CONTRADICTION_HELD",
                    decision=AuditDecision.CONFLICT_HELD,
                    rationale=contradiction_report.contradictions[0].reason,
                    branch_name=branch_name,
                    source_link=source_link,
                    metadata={
                        "held_id": held.held_id,
                        "used_nli": contradiction_report.used_nli,
                    },
                )
                self.provenance.record_audit(
                    session_id,
                    estimate_tokens(contradiction_report.contradictions[0].reason),
                    round((time.perf_counter() - audit_t0) * 1000.0, 3),
                )
                return TurnProcessingOutcome(
                    pending_id=pending_id,
                    status="held_contradiction",
                    held_commit=held,
                    contradiction_report=contradiction_report,
                )

            # 4. Async Valuation Pipeline
            trust_weight = 1.0 if trust_level == TrustLevel.USER else 0.85
            valuation = await self.valuation_model.evaluate(
                text,
                facets=merged_facets,
                goal_text=self._goals.get(session_id),
                existing_nodes=existing_nodes,
                trust_level_weight=trust_weight,
            )
            self.provenance.record_valuation(
                session_id, valuation.tokens_used, valuation.latency_ms
            )

            # 5. Multi-view generation for non-archived nodes
            mv = await self.multiview_generator.generate(
                text, merged_facets, valuation.decision
            )
            self.provenance.record_multiview(session_id, mv.tokens_used, mv.latency_ms)

            # 6. Boundary detection
            recent = self.overlay.recent_turns(session_id, branch_name)
            boundary = await self.boundary_detector.detect(text, recent)
            self.provenance.record_boundary(
                session_id, boundary.tokens_used, boundary.latency_ms
            )
            self.overlay.record_turn(session_id, branch_name, text)

            extra_views: dict[str, Any] = {}
            if valuation.decision != MemoryTier.ARCHIVE:
                extra_views["qa_pairs"] = [q.model_dump() for q in mv.qa_pairs]

            is_untrusted = trust_level in (TrustLevel.EXTERNAL, TrustLevel.TOOL)
            effective_tier = (
                MemoryTier.SUMMARIZE
                if (is_untrusted and valuation.decision == MemoryTier.KEEP)
                else valuation.decision
            )
            node_create = MemoryNodeCreate(
                id=draft_id,
                parent_node_id=parent_node_id,
                content=text,
                summary=mv.summary,
                tier=effective_tier,
                facets=merged_facets,
                confidence=valuation.confidence,
                source_link=source_link,
                trust_level=trust_level,
                retention_policy=retention_policy,
                status=NodeStatus.QUARANTINED if is_untrusted else NodeStatus.ACTIVE,
                extra_views=extra_views,
            )

            if self.auto_commit_on_boundary_only and not boundary.should_commit and not force_commit:
                # Keep buffered in pending overlay until next boundary shift
                return TurnProcessingOutcome(
                    pending_id=pending_id,
                    status="buffered_pending_boundary",
                    valuation=valuation,
                    boundary=boundary,
                    contradiction_report=contradiction_report,
                )

            topic_label = boundary.trigger_reason or "turn_commit"
            trigger_reason = boundary.trigger_reason or "valuation_commit"

            audit_t0 = time.perf_counter()
            cmt = await self.store.commit(
                session_id,
                branch_name=branch_name,
                adds=[node_create],
                topic_label=topic_label,
                trigger_reason=trigger_reason,
                author=author,
                rationale=valuation.rationale,
            )
            self.provenance.record_audit(
                session_id,
                estimate_tokens(valuation.rationale),
                round((time.perf_counter() - audit_t0) * 1000.0, 3),
            )

            committed_node = await self.store.get_node(
                session_id, draft_id, branch_name=branch_name
            )
            if committed_node.status == NodeStatus.ACTIVE:
                await self._index_node(session_id, branch_name, committed_node)
            self.overlay.remove_inflight(session_id, branch_name, pending_id)

            return TurnProcessingOutcome(
                pending_id=pending_id,
                status="committed",
                commit_id=cmt.id,
                valuation=valuation,
                boundary=boundary,
                contradiction_report=contradiction_report,
            )
        except Exception:
            self.overlay.remove_inflight(session_id, branch_name, pending_id)
            raise

    async def _index_node(
        self, session_id: str, branch_name: str, node: MemoryNode
    ) -> None:
        qa_pairs = (
            node.extra_views.get("qa_pairs", [])
            if isinstance(node.extra_views, dict)
            else []
        )
        qa_text = " ".join(
            f"{q.get('question', '')} {q.get('answer', '')}" for q in qa_pairs
        )
        facet_text = " ".join(f"{k} {v}" for k, v in node.facets.items())
        full_text = " ".join(
            part for part in [node.content, node.summary or "", facet_text, qa_text] if part
        )
        vec = (await self.embedder.embed([full_text]))[0]
        await self.vector_store.upsert(
            [
                VectorDocument(
                    logical_node_id=node.id,
                    session_id=session_id,
                    branch_name=branch_name,
                    text=full_text,
                    embedding=vec,
                    metadata={"tier": node.tier.value, "confidence": node.confidence},
                )
            ]
        )
