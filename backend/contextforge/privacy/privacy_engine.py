"""Privacy engine: PII scanning, selective crypto-shred purge, quarantine defense, and purge verification."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from contextforge.domain.enums import (
    AuditDecision,
    MemoryTier,
    NodeStatus,
    TrustLevel,
)
from contextforge.domain.models import (
    TOMBSTONE_SENTINEL,
    Commit,
    MemoryNode,
    MemoryNodeCreate,
    MemoryNodeUpdate,
    TombstonePurgeResult,
)
from contextforge.intelligence.engine import MemoryIntelligenceEngine
from contextforge.privacy.pii import HybridPIIDetector, PIIScanItem
from contextforge.services.dag_store import ContextForgeStore, NotFoundError


def _toposort_exported_nodes(raw_nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_id = {n["id"]: n for n in raw_nodes}
    ordered: list[dict[str, Any]] = []
    visited: set[str] = set()

    def _visit(nid: str) -> None:
        if nid in visited or nid not in by_id:
            return
        pid = by_id[nid].get("parent_node_id")
        if pid:
            _visit(pid)
        visited.add(nid)
        ordered.append(by_id[nid])

    for n in raw_nodes:
        _visit(n["id"])
    return ordered


class PurgeVerificationCheck(BaseModel):
    """Individual unrecoverability check result."""

    vector: str  # "key_destroyed" | "retrieval" | "rollback" | "export"
    passed: bool
    detail: str


class PurgeVerificationReport(BaseModel):
    """Proof that purged content cannot be recovered via retrieval, rollback, or export."""

    session_id: str
    logical_node_id: str
    verified_unrecoverable: bool
    checks: list[PurgeVerificationCheck] = Field(default_factory=list)


def apply_poisoning_quarantine(node_create: MemoryNodeCreate) -> MemoryNodeCreate:
    """Quarantine external/tool content away from KEEP anchors until a user confirms."""
    if node_create.trust_level in (TrustLevel.EXTERNAL, TrustLevel.TOOL):
        safe_tier = (
            MemoryTier.SUMMARIZE
            if node_create.tier == MemoryTier.KEEP
            else node_create.tier
        )
        return node_create.model_copy(
            update={
                "status": NodeStatus.QUARANTINED,
                "tier": safe_tier,
            }
        )
    return node_create


class PrivacyEngine:
    """Coordinates regex+NER PII tagging, selective purge, poisoning defense, and export/verification."""

    def __init__(
        self,
        store: ContextForgeStore,
        intelligence: MemoryIntelligenceEngine | None = None,
        pii_detector: HybridPIIDetector | None = None,
    ) -> None:
        self.store = store
        self.intelligence = intelligence
        self.pii_detector = pii_detector or HybridPIIDetector()

    async def scan_session_pii(
        self,
        session_id: str,
        *,
        branch_name: str | None = None,
    ) -> list[PIIScanItem]:
        """Tag all active nodes in a branch that contain regex or NER PII."""
        nodes = await self.store.list_nodes(session_id, branch_name=branch_name)
        results: list[PIIScanItem] = []
        for node in nodes:
            if node.status == NodeStatus.TOMBSTONED:
                continue
            combined_text = node.content
            if node.facets:
                combined_text += " " + " ".join(f"{k}: {v}" for k, v in node.facets.items())
            spans = await self.pii_detector.tag_spans(combined_text)
            if spans:
                results.append(
                    PIIScanItem(
                        logical_node_id=node.id,
                        spans=spans,
                        pii_tags=sorted({s.entity_type for s in spans}),
                    )
                )
        return results

    async def selective_purge(
        self,
        session_id: str,
        logical_node_id: str,
        *,
        branch_name: str | None = None,
        actor: str = "privacy_officer",
        rationale: str = "Selective PII crypto-shredding purge",
        source_link: str | None = None,
    ) -> TombstonePurgeResult:
        """Crypto-shred node in DAG store AND remove vectors/pending entries from intelligence layer."""
        sess = await self.store.get_session(session_id)
        target_branch = branch_name or sess.active_branch

        purge_res = await self.store.purge_node(
            session_id,
            logical_node_id,
            branch_name=target_branch,
            actor=actor,
            rationale=rationale,
            source_link=source_link,
        )

        if self.intelligence is not None:
            await self.intelligence.vector_store.delete(
                session_id, target_branch, [logical_node_id]
            )
            # Also drop any matching in-flight pending entry
            for pend in self.intelligence.overlay.list_inflight(session_id, target_branch):
                if (pend.node_draft.id or pend.pending_id) == logical_node_id:
                    self.intelligence.overlay.remove_inflight(
                        session_id, target_branch, pend.pending_id
                    )

        return purge_res

    async def confirm_quarantined_node(
        self,
        session_id: str,
        logical_node_id: str,
        *,
        branch_name: str | None = None,
        promote_to_keep: bool = True,
        actor: str = "user",
        rationale: str = "User confirmed quarantined external/tool memory",
    ) -> tuple[Commit, MemoryNode]:
        """Promote a quarantined external/tool node to active (and optionally KEEP anchor)."""
        sess = await self.store.get_session(session_id)
        target_branch = branch_name or sess.active_branch
        node = await self.store.get_node(
            session_id, logical_node_id, branch_name=target_branch
        )
        new_tier = MemoryTier.KEEP if promote_to_keep else node.tier
        cmt = await self.store.commit(
            session_id,
            branch_name=target_branch,
            updates={
                logical_node_id: MemoryNodeUpdate(
                    status=NodeStatus.ACTIVE,
                    tier=new_tier,
                )
            },
            topic_label=f"quarantine_confirmed:{logical_node_id}",
            trigger_reason="user_quarantine_confirmation",
            author=actor,
            rationale=rationale,
        )
        confirmed = await self.store.get_node(
            session_id, logical_node_id, branch_name=target_branch
        )
        if self.intelligence is not None:
            await self.intelligence._index_node(session_id, target_branch, confirmed)
        return cmt, confirmed

    async def export_session_state(self, session_id: str) -> dict[str, Any]:
        """Export full session state (branches, commits, active/tombstoned nodes, audit log) as JSON."""
        sess = await self.store.get_session(session_id)
        branches = await self.store.list_branches(session_id)

        branch_commits: dict[str, list[dict[str, Any]]] = {}
        branch_nodes: dict[str, list[dict[str, Any]]] = {}
        for br in branches:
            hist = await self.store.get_commit_history(session_id, branch_name=br.name)
            branch_commits[br.name] = [c.model_dump(mode="json") for c in hist]
            nodes = await self.store.list_nodes(
                session_id, branch_name=br.name, include_tombstoned=True
            )
            branch_nodes[br.name] = [n.model_dump(mode="json") for n in nodes]

        audit = await self.store.get_audit_log(session_id, limit=5000)
        return {
            "schema_version": "1.0",
            "session": sess.model_dump(mode="json"),
            "branches": [b.model_dump(mode="json") for b in branches],
            "commits_by_branch": branch_commits,
            "nodes_by_branch": branch_nodes,
            "audit_log": [a.model_dump(mode="json") for a in audit],
        }

    async def import_session_state(
        self,
        payload: dict[str, Any],
        *,
        new_session_id: str | None = None,
        actor: str = "importer",
    ) -> str:
        """Import a previously exported JSON session snapshot into a new isolated session."""
        sess_data = payload["session"]
        sid = new_session_id or f"{sess_data['id']}_imported"
        active_branch = sess_data.get("active_branch", "main")
        created_sess = await self.store.create_session(
            name=sess_data["name"],
            author=actor,
            default_branch="main",
            session_id=sid,
            metadata=sess_data.get("metadata", {}),
        )

        branches = payload.get("branches", [])
        nodes_by_branch = payload.get("nodes_by_branch", {})

        # Ensure non-main branches exist and replay non-tombstoned nodes cleanly
        for br in branches:
            bname = br["name"]
            if bname != "main":
                await self.store.create_branch(
                    created_sess.id,
                    bname,
                    from_branch="main",
                    author=actor,
                    rationale="Imported branch from JSON snapshot",
                )

        for br in branches:
            bname = br["name"]
            raw_nodes = nodes_by_branch.get(bname, [])
            ordered = _toposort_exported_nodes(raw_nodes)

            adds: list[MemoryNodeCreate] = []
            tomb_ids: list[str] = []
            for n in ordered:
                is_tomb = n.get("status") == NodeStatus.TOMBSTONED.value
                adds.append(
                    MemoryNodeCreate(
                        id=n["id"],
                        parent_node_id=n.get("parent_node_id"),
                        content=TOMBSTONE_SENTINEL if is_tomb else n["content"],
                        summary=None if is_tomb else n.get("summary"),
                        tier=MemoryTier(n["tier"]),
                        facets={} if is_tomb else n.get("facets", {}),
                        confidence=0 if is_tomb else n.get("confidence", 100),
                        source_link=n.get("source_link"),
                        trust_level=TrustLevel(n.get("trust_level", "user")),
                        status=NodeStatus(n.get("status", "active")),
                        extra_views={} if is_tomb else n.get("extra_views", {}),
                    )
                )
                if is_tomb:
                    tomb_ids.append(n["id"])

            if adds:
                await self.store.commit(
                    created_sess.id,
                    branch_name=bname,
                    adds=adds,
                    topic_label="json_import",
                    trigger_reason="state_import",
                    author=actor,
                    rationale=f"Imported {len(adds)} node(s) on branch '{bname}'",
                )
                for tid in tomb_ids:
                    await self.store.purge_node(
                        created_sess.id,
                        tid,
                        branch_name=bname,
                        actor=actor,
                        rationale="Preserve tombstoned status on import",
                    )

        if active_branch != "main":
            await self.store.switch_branch(
                created_sess.id, active_branch, actor=actor, rationale="Restore active branch"
            )
        await self.store.log_audit_event(
            created_sess.id,
            actor=actor,
            action="STATE_IMPORT",
            decision=AuditDecision.ACCEPTED,
            rationale="Completed JSON state import",
            branch_name=active_branch,
        )
        return created_sess.id

    async def verify_purge_unrecoverable(
        self,
        session_id: str,
        logical_node_id: str,
        *,
        probe_terms: list[str] | None = None,
        branch_name: str | None = None,
    ) -> PurgeVerificationReport:
        """Prove purged content cannot be recovered via retrieval, rollback, or JSON export."""
        sess = await self.store.get_session(session_id)
        target_branch = branch_name or sess.active_branch
        terms = [t for t in (probe_terms or []) if t]
        checks: list[PurgeVerificationCheck] = []

        # 1. Per-node encryption key destroyed
        key_gone = await self.store.is_node_key_destroyed(logical_node_id)
        checks.append(
            PurgeVerificationCheck(
                vector="key_destroyed",
                passed=key_gone,
                detail=(
                    "Per-node AES-256-GCM key destroyed"
                    if key_gone
                    else "Per-node encryption key still present"
                ),
            )
        )

        # 2. Retrieval check
        retrieval_ok = True
        retrieval_detail = "No purged content found in retrieval"
        if self.intelligence is not None:
            query_text = " ".join(terms) if terms else logical_node_id
            ctx = await self.intelligence.retrieve_and_reconstruct(
                session_id,
                query_text,
                branch_name=target_branch,
                token_budget=1000,
            )
            rendered = ctx.rendered_context
            leaked_terms = [t for t in terms if t.lower() in rendered.lower()]
            if any(i.logical_node_id == logical_node_id for i in ctx.included_items) or leaked_terms:
                retrieval_ok = False
                retrieval_detail = f"Leaked via retrieval: {leaked_terms or logical_node_id}"
        checks.append(
            PurgeVerificationCheck(
                vector="retrieval",
                passed=retrieval_ok,
                detail=retrieval_detail,
            )
        )

        # 3. Rollback / historical commit check (test every commit in branch history)
        history = await self.store.get_commit_history(session_id, branch_name=target_branch)
        rollback_ok = True
        rollback_detail = "All historical commits return tombstone; rollback cannot recover content"
        for cmt in history:
            try:
                hist_node = await self.store.get_node(
                    session_id, logical_node_id, commit_id=cmt.id
                )
                if hist_node.status != NodeStatus.TOMBSTONED or hist_node.content != TOMBSTONE_SENTINEL:
                    rollback_ok = False
                    rollback_detail = f"Commit '{cmt.id}' still returned non-tombstoned content"
                    break
            except NotFoundError:
                continue
        if rollback_ok and len(history) >= 2:
            # Also verify a non-mutating check against earliest parent with the node
            for cmt in reversed(history):
                if any(d.logical_node_id == logical_node_id for d in cmt.node_deltas):
                    nodes_at_c = await self.store.list_nodes(
                        session_id, commit_id=cmt.id, include_tombstoned=True
                    )
                    for n in nodes_at_c:
                        if n.id == logical_node_id and (
                            n.status != NodeStatus.TOMBSTONED or any(t in n.content for t in terms)
                        ):
                            rollback_ok = False
                            rollback_detail = f"Pre-purge commit '{cmt.id}' exposed content"
                    break
        checks.append(
            PurgeVerificationCheck(
                vector="rollback",
                passed=rollback_ok,
                detail=rollback_detail,
            )
        )

        # 4. Export check
        exported = await self.export_session_state(session_id)
        exported_str = json.dumps(exported)
        leaked_export = [t for t in terms if t in exported_str]
        export_ok = len(leaked_export) == 0
        checks.append(
            PurgeVerificationCheck(
                vector="export",
                passed=export_ok,
                detail=(
                    "Exported JSON contains no purged content"
                    if export_ok
                    else f"Leaked in JSON export: {leaked_export}"
                ),
            )
        )

        return PurgeVerificationReport(
            session_id=session_id,
            logical_node_id=logical_node_id,
            verified_unrecoverable=all(c.passed for c in checks),
            checks=checks,
        )
