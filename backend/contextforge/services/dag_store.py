"""Core DAG memory store, structural sharing, subtree isolation, merge, rollback, incremental updates, audit, and crypto-shredding."""

from __future__ import annotations

import json
import time
import uuid
from collections import deque
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from contextforge.db.base import DatabaseManager
from contextforge.db.tables import (
    AuditLogRecord,
    BranchRecord,
    CommitDeltaRecord,
    CommitParentRecord,
    CommitRecord,
    MemoryNodeVersionRecord,
    NodeKeyRecord,
    SessionRecord,
)
from contextforge.domain.enums import (
    AuditDecision,
    ConflictResolutionPolicy,
    DeltaOp,
    MemoryTier,
    NodeStatus,
    TrustLevel,
)
from contextforge.domain.interfaces import CryptoProvider, HierarchySummarizer
from contextforge.domain.models import (
    TOMBSTONE_SENTINEL,
    AuditEntry,
    Branch,
    Commit,
    IncrementalEditResult,
    ManualConflictResolution,
    MemoryNode,
    MemoryNodeCreate,
    MemoryNodeUpdate,
    MergeConflict,
    MergeResult,
    NodeDelta,
    RetentionPolicy,
    Session,
    TombstonePurgeResult,
    UpdateCostMetrics,
)
from contextforge.services.crypto import AESGCMCryptoProvider
from contextforge.services.summarizer import DeterministicHierarchySummarizer


class ContextForgeError(Exception):
    """Base domain error for ContextForge."""


class NotFoundError(ContextForgeError):
    """Raised when a session, branch, commit, or node does not exist in scope."""


class ConflictError(ContextForgeError):
    """Raised on invalid state transitions or duplicate identifiers."""


class TombstonedNodeError(ContextForgeError):
    """Raised when attempting to mutate or decrypt a crypto-shredded node."""


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)


class ContextForgeStore:
    """Async DAG-backed memory store implementing Part A core guarantees."""

    def __init__(
        self,
        db: DatabaseManager,
        crypto: CryptoProvider | None = None,
        summarizer: HierarchySummarizer | None = None,
    ) -> None:
        self.db = db
        self.crypto: CryptoProvider = crypto or AESGCMCryptoProvider()
        self.summarizer: HierarchySummarizer = summarizer or DeterministicHierarchySummarizer()

    # ------------------------------------------------------------------
    # Session & Branch management
    # ------------------------------------------------------------------

    async def create_session(
        self,
        name: str,
        *,
        author: str = "system",
        default_branch: str = "main",
        session_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> Session:
        """Create a new isolated memory session with an initial root commit and branch."""
        sid = session_id or _new_id("sess")
        root_commit_id = _new_id("cmt")
        branch_id = _new_id("br")
        now = _utcnow()

        async with self.db.session() as db_sess:
            existing = await db_sess.get(SessionRecord, sid)
            if existing is not None:
                raise ConflictError(f"Session '{sid}' already exists")

            sess_rec = SessionRecord(
                id=sid,
                name=name,
                active_branch=default_branch,
                metadata_json=metadata or {},
                created_at=now,
            )
            root_commit = CommitRecord(
                id=root_commit_id,
                session_id=sid,
                branch_name=default_branch,
                topic_label="root",
                trigger_reason="session_init",
                author=author,
                timestamp=now,
                is_rollback=False,
            )
            branch_rec = BranchRecord(
                id=branch_id,
                session_id=sid,
                name=default_branch,
                head_commit_id=root_commit_id,
                base_commit_id=root_commit_id,
                created_by=author,
                created_at=now,
            )
            db_sess.add(sess_rec)
            await db_sess.flush()
            db_sess.add_all([root_commit, branch_rec])
            await db_sess.flush()
            await self._append_audit(
                db_sess,
                session_id=sid,
                commit_id=root_commit_id,
                branch_name=default_branch,
                actor=author,
                action="SESSION_CREATE",
                decision=AuditDecision.CREATED,
                rationale=f"Initialized session '{name}' with branch '{default_branch}'",
                after_hash=self.crypto.hash_text(root_commit_id),
            )
            return self._to_session(sess_rec)

    async def get_session(self, session_id: str) -> Session:
        """Fetch session metadata."""
        async with self.db.session() as db_sess:
            rec = await db_sess.get(SessionRecord, session_id)
            if rec is None:
                raise NotFoundError(f"Session '{session_id}' not found")
            return self._to_session(rec)

    async def list_sessions(self) -> list[Session]:
        """List all sessions ordered newest first."""
        async with self.db.session() as db_sess:
            rows = (
                await db_sess.execute(
                    select(SessionRecord).order_by(SessionRecord.created_at.desc())
                )
            ).scalars().all()
            return [self._to_session(r) for r in rows]

    async def create_branch(
        self,
        session_id: str,
        branch_name: str,
        *,
        from_commit_id: str | None = None,
        from_branch: str | None = None,
        author: str = "system",
        rationale: str = "Branch created",
    ) -> Branch:
        """Create a branch from any commit ID (or from a branch's current head)."""
        async with self.db.session() as db_sess:
            sess_rec = await self._require_session(db_sess, session_id)
            existing = await self._get_branch_record(db_sess, session_id, branch_name)
            if existing is not None:
                raise ConflictError(f"Branch '{branch_name}' already exists in session '{session_id}'")

            if from_commit_id is not None:
                base_commit = await db_sess.get(CommitRecord, from_commit_id)
                if base_commit is None or base_commit.session_id != session_id:
                    raise NotFoundError(f"Commit '{from_commit_id}' not found in session '{session_id}'")
                target_commit_id = base_commit.id
            else:
                src_name = from_branch or sess_rec.active_branch
                src_branch = await self._require_branch(db_sess, session_id, src_name)
                target_commit_id = src_branch.head_commit_id

            now = _utcnow()
            rec = BranchRecord(
                id=_new_id("br"),
                session_id=session_id,
                name=branch_name,
                head_commit_id=target_commit_id,
                base_commit_id=target_commit_id,
                created_by=author,
                created_at=now,
            )
            db_sess.add(rec)
            await self._append_audit(
                db_sess,
                session_id=session_id,
                commit_id=target_commit_id,
                branch_name=branch_name,
                actor=author,
                action="BRANCH_CREATE",
                decision=AuditDecision.BRANCHED,
                rationale=rationale,
                before_hash=self.crypto.hash_text(target_commit_id or ""),
                after_hash=self.crypto.hash_text(f"{branch_name}:{target_commit_id}"),
            )
            return self._to_branch(rec)

    async def get_branch(self, session_id: str, branch_name: str) -> Branch:
        """Retrieve a branch pointer."""
        async with self.db.session() as db_sess:
            rec = await self._require_branch(db_sess, session_id, branch_name)
            return self._to_branch(rec)

    async def list_branches(self, session_id: str) -> list[Branch]:
        """List all branches in a session."""
        async with self.db.session() as db_sess:
            await self._require_session(db_sess, session_id)
            rows = (
                await db_sess.execute(
                    select(BranchRecord)
                    .where(BranchRecord.session_id == session_id)
                    .order_by(BranchRecord.created_at.asc())
                )
            ).scalars().all()
            return [self._to_branch(r) for r in rows]

    async def switch_branch(
        self,
        session_id: str,
        branch_name: str,
        *,
        actor: str = "system",
        rationale: str = "Switched active branch",
    ) -> Session:
        """Change the session's active branch (enforcing subtree isolation on default reads)."""
        async with self.db.session() as db_sess:
            sess_rec = await self._require_session(db_sess, session_id)
            target_branch = await self._require_branch(db_sess, session_id, branch_name)
            prev_branch = sess_rec.active_branch
            sess_rec.active_branch = target_branch.name
            await self._append_audit(
                db_sess,
                session_id=session_id,
                commit_id=target_branch.head_commit_id,
                branch_name=branch_name,
                actor=actor,
                action="BRANCH_SWITCH",
                decision=AuditDecision.ACCEPTED,
                rationale=rationale,
                before_hash=self.crypto.hash_text(prev_branch),
                after_hash=self.crypto.hash_text(branch_name),
            )
            return self._to_session(sess_rec)

    # ------------------------------------------------------------------
    # Commit creation with delta / structural sharing
    # ------------------------------------------------------------------

    async def commit(
        self,
        session_id: str,
        *,
        adds: Sequence[MemoryNodeCreate] = (),
        updates: dict[str, MemoryNodeUpdate] | None = None,
        deletes: Sequence[str] = (),
        branch_name: str | None = None,
        topic_label: str | None = None,
        trigger_reason: str = "manual_commit",
        author: str = "system",
        rationale: str | None = None,
    ) -> Commit:
        """Create a delta commit on a branch using structural sharing for unchanged nodes."""
        updates = updates or {}
        async with self.db.session() as db_sess:
            sess_rec = await self._require_session(db_sess, session_id)
            target_branch_name = branch_name or sess_rec.active_branch
            branch_rec = await self._require_branch(db_sess, session_id, target_branch_name)
            parent_commit_id = branch_rec.head_commit_id

            current_state = await self._resolve_version_map_at_commit(
                db_sess, session_id, parent_commit_id
            )

            commit_id = _new_id("cmt")
            now = _utcnow()
            commit_rec = CommitRecord(
                id=commit_id,
                session_id=session_id,
                branch_name=target_branch_name,
                topic_label=topic_label,
                trigger_reason=trigger_reason,
                author=author,
                timestamp=now,
                is_rollback=False,
            )
            db_sess.add(commit_rec)
            await db_sess.flush()
            if parent_commit_id is not None:
                db_sess.add(
                    CommitParentRecord(commit_id=commit_id, parent_id=parent_commit_id, ordinal=0)
                )

            deltas: list[NodeDelta] = []
            touched_ids: set[str] = set()

            # 1. Process additions
            for item in adds:
                nid = item.id or _new_id("node")
                if nid in current_state or nid in touched_ids:
                    raise ConflictError(f"Node '{nid}' already exists on branch '{target_branch_name}'")
                if item.parent_node_id is not None and item.parent_node_id not in current_state and all(
                    (a.id != item.parent_node_id) for a in adds
                ):
                    raise NotFoundError(
                        f"Parent node '{item.parent_node_id}' not visible on branch '{target_branch_name}'"
                    )

                key_rec = await self._get_or_create_node_key(db_sess, session_id, nid)
                if key_rec.is_destroyed or key_rec.key_material is None:
                    raise TombstonedNodeError(f"Node '{nid}' was crypto-shredded and cannot be reused")

                ver_rec = await self._create_encrypted_version(
                    db_sess,
                    session_id=session_id,
                    logical_node_id=nid,
                    commit_id=commit_id,
                    key_material=key_rec.key_material,
                    parent_node_id=item.parent_node_id,
                    content=item.content,
                    summary=item.summary,
                    tier=item.tier,
                    facets=item.facets,
                    confidence=item.confidence,
                    source_link=item.source_link,
                    trust_level=item.trust_level,
                    retention_policy=item.retention_policy,
                    status=item.status,
                    extra_views=item.extra_views,
                    created_at=now,
                )
                delta = NodeDelta(
                    logical_node_id=nid,
                    op=DeltaOp.ADD,
                    prev_version_id=None,
                    new_version_id=ver_rec.version_id,
                )
                deltas.append(delta)
                touched_ids.add(nid)
                current_state[nid] = ver_rec.version_id
                await db_sess.flush()
                db_sess.add(
                    CommitDeltaRecord(
                        id=_new_id("dlt"),
                        commit_id=commit_id,
                        logical_node_id=nid,
                        op=DeltaOp.ADD.value,
                        prev_version_id=None,
                        new_version_id=ver_rec.version_id,
                    )
                )
                await self._append_audit(
                    db_sess,
                    session_id=session_id,
                    commit_id=commit_id,
                    logical_node_id=nid,
                    branch_name=target_branch_name,
                    actor=author,
                    action="NODE_ADD",
                    decision=AuditDecision.ACCEPTED,
                    rationale=rationale or trigger_reason,
                    source_link=item.source_link,
                    before_hash=None,
                    after_hash=self._combine_hashes(ver_rec),
                )

            # 2. Process updates
            for nid, patch in updates.items():
                if nid in touched_ids:
                    raise ConflictError(f"Duplicate delta for node '{nid}' in single commit")
                prev_vid = current_state.get(nid)
                if prev_vid is None:
                    raise NotFoundError(f"Node '{nid}' not found on branch '{target_branch_name}'")

                prev_rec = await db_sess.get(MemoryNodeVersionRecord, prev_vid)
                assert prev_rec is not None
                if prev_rec.status == NodeStatus.TOMBSTONED.value:
                    raise TombstonedNodeError(f"Cannot update tombstoned node '{nid}'")

                key_rec = await db_sess.get(NodeKeyRecord, nid)
                if key_rec is None or key_rec.is_destroyed or key_rec.key_material is None:
                    raise TombstonedNodeError(f"Encryption key for node '{nid}' is destroyed")

                prev_node = await self._decode_version(db_sess, prev_rec)
                if patch.parent_node_id is not None and patch.parent_node_id not in current_state:
                    raise NotFoundError(
                        f"Parent node '{patch.parent_node_id}' not visible on branch '{target_branch_name}'"
                    )

                ver_rec = await self._create_encrypted_version(
                    db_sess,
                    session_id=session_id,
                    logical_node_id=nid,
                    commit_id=commit_id,
                    key_material=key_rec.key_material,
                    parent_node_id=patch.parent_node_id if patch.parent_node_id is not None else prev_node.parent_node_id,
                    content=patch.content if patch.content is not None else prev_node.content,
                    summary=patch.summary if patch.summary is not None else prev_node.summary,
                    tier=patch.tier if patch.tier is not None else prev_node.tier,
                    facets=patch.facets if patch.facets is not None else prev_node.facets,
                    confidence=patch.confidence if patch.confidence is not None else prev_node.confidence,
                    source_link=patch.source_link if patch.source_link is not None else prev_node.source_link,
                    trust_level=patch.trust_level if patch.trust_level is not None else prev_node.trust_level,
                    retention_policy=(
                        patch.retention_policy
                        if patch.retention_policy is not None
                        else prev_node.retention_policy
                    ),
                    status=patch.status if patch.status is not None else prev_node.status,
                    extra_views=patch.extra_views if patch.extra_views is not None else prev_node.extra_views,
                    created_at=now,
                )
                delta = NodeDelta(
                    logical_node_id=nid,
                    op=DeltaOp.UPDATE,
                    prev_version_id=prev_vid,
                    new_version_id=ver_rec.version_id,
                )
                deltas.append(delta)
                touched_ids.add(nid)
                current_state[nid] = ver_rec.version_id
                await db_sess.flush()
                db_sess.add(
                    CommitDeltaRecord(
                        id=_new_id("dlt"),
                        commit_id=commit_id,
                        logical_node_id=nid,
                        op=DeltaOp.UPDATE.value,
                        prev_version_id=prev_vid,
                        new_version_id=ver_rec.version_id,
                    )
                )
                await self._append_audit(
                    db_sess,
                    session_id=session_id,
                    commit_id=commit_id,
                    logical_node_id=nid,
                    branch_name=target_branch_name,
                    actor=author,
                    action="NODE_UPDATE",
                    decision=AuditDecision.ACCEPTED,
                    rationale=rationale or trigger_reason,
                    source_link=ver_rec.source_link,
                    before_hash=self._combine_hashes(prev_rec),
                    after_hash=self._combine_hashes(ver_rec),
                )

            # 3. Process soft deletes (non-tombstone branch removal)
            for nid in deletes:
                if nid in touched_ids:
                    raise ConflictError(f"Duplicate delta for node '{nid}' in single commit")
                prev_vid = current_state.get(nid)
                if prev_vid is None:
                    raise NotFoundError(f"Node '{nid}' not found on branch '{target_branch_name}'")
                prev_rec = await db_sess.get(MemoryNodeVersionRecord, prev_vid)
                assert prev_rec is not None

                delta = NodeDelta(
                    logical_node_id=nid,
                    op=DeltaOp.DELETE,
                    prev_version_id=prev_vid,
                    new_version_id=None,
                )
                deltas.append(delta)
                touched_ids.add(nid)
                current_state.pop(nid, None)
                db_sess.add(
                    CommitDeltaRecord(
                        id=_new_id("dlt"),
                        commit_id=commit_id,
                        logical_node_id=nid,
                        op=DeltaOp.DELETE.value,
                        prev_version_id=prev_vid,
                        new_version_id=None,
                    )
                )
                await self._append_audit(
                    db_sess,
                    session_id=session_id,
                    commit_id=commit_id,
                    logical_node_id=nid,
                    branch_name=target_branch_name,
                    actor=author,
                    action="NODE_DELETE",
                    decision=AuditDecision.ACCEPTED,
                    rationale=rationale or trigger_reason,
                    source_link=prev_rec.source_link,
                    before_hash=self._combine_hashes(prev_rec),
                    after_hash=None,
                )

            branch_rec.head_commit_id = commit_id
            return Commit(
                id=commit_id,
                session_id=session_id,
                parent_ids=[parent_commit_id] if parent_commit_id else [],
                branch=target_branch_name,
                topic_label=topic_label,
                trigger_reason=trigger_reason,
                node_deltas=deltas,
                author=author,
                timestamp=now,
                is_rollback=False,
            )

    # ------------------------------------------------------------------
    # Subtree-isolated reads
    # ------------------------------------------------------------------

    async def get_node(
        self,
        session_id: str,
        logical_node_id: str,
        *,
        branch_name: str | None = None,
        commit_id: str | None = None,
    ) -> MemoryNode:
        """Read a single node strictly scoped to the active/specified branch or commit ancestors."""
        async with self.db.session() as db_sess:
            target_commit_id = await self._resolve_target_commit(
                db_sess, session_id, branch_name=branch_name, commit_id=commit_id
            )
            state = await self._resolve_version_map_at_commit(db_sess, session_id, target_commit_id)
            vid = state.get(logical_node_id)
            if vid is None:
                raise NotFoundError(
                    f"Node '{logical_node_id}' is not present in commit '{target_commit_id}'"
                )
            rec = await db_sess.get(MemoryNodeVersionRecord, vid)
            assert rec is not None
            return await self._decode_version(db_sess, rec)

    async def list_nodes(
        self,
        session_id: str,
        *,
        branch_name: str | None = None,
        commit_id: str | None = None,
        include_tombstoned: bool = False,
        tier: MemoryTier | None = None,
        exclude_tiers: set[MemoryTier] | None = None,
    ) -> list[MemoryNode]:
        """List all nodes visible on the active/specified branch lineage (subtree isolated)."""
        async with self.db.session() as db_sess:
            target_commit_id = await self._resolve_target_commit(
                db_sess, session_id, branch_name=branch_name, commit_id=commit_id
            )
            state = await self._resolve_version_map_at_commit(db_sess, session_id, target_commit_id)
            if not state:
                return []

            rows = (
                await db_sess.execute(
                    select(MemoryNodeVersionRecord).where(
                        MemoryNodeVersionRecord.version_id.in_(list(state.values()))
                    )
                )
            ).scalars().all()
            by_vid = {r.version_id: r for r in rows}

            nodes: list[MemoryNode] = []
            for nid in sorted(state.keys()):
                rec = by_vid[state[nid]]
                if not include_tombstoned and rec.status == NodeStatus.TOMBSTONED.value:
                    continue
                rec_tier = MemoryTier(rec.tier)
                if tier is not None and rec_tier != tier:
                    continue
                if exclude_tiers is not None and rec_tier in exclude_tiers:
                    continue
                node = await self._decode_version(db_sess, rec)
                if not include_tombstoned and node.is_tombstoned:
                    continue
                nodes.append(node)
            return nodes

    async def get_commit(self, session_id: str, commit_id: str) -> Commit:
        """Fetch commit metadata and its delta list."""
        async with self.db.session() as db_sess:
            rec = await db_sess.get(CommitRecord, commit_id)
            if rec is None or rec.session_id != session_id:
                raise NotFoundError(f"Commit '{commit_id}' not found in session '{session_id}'")
            return await self._hydrate_commit(db_sess, rec)

    async def get_commit_history(
        self,
        session_id: str,
        *,
        branch_name: str | None = None,
    ) -> list[Commit]:
        """Return commits strictly along the specified/active branch ancestry (newest first)."""
        async with self.db.session() as db_sess:
            head_id = await self._resolve_target_commit(
                db_sess, session_id, branch_name=branch_name
            )
            if head_id is None:
                return []

            visited: set[str] = set()
            ordered_ids: list[str] = []
            queue: deque[str] = deque([head_id])
            while queue:
                cid = queue.popleft()
                if cid in visited:
                    continue
                visited.add(cid)
                ordered_ids.append(cid)
                parent_rows = (
                    await db_sess.execute(
                        select(CommitParentRecord)
                        .where(CommitParentRecord.commit_id == cid)
                        .order_by(CommitParentRecord.ordinal.asc())
                    )
                ).scalars().all()
                for p in parent_rows:
                    if p.parent_id not in visited:
                        queue.append(p.parent_id)

            commit_rows = (
                await db_sess.execute(
                    select(CommitRecord).where(CommitRecord.id.in_(ordered_ids))
                )
            ).scalars().all()
            by_id = {c.id: c for c in commit_rows}
            return [await self._hydrate_commit(db_sess, by_id[cid]) for cid in ordered_ids]

    async def diff_commits(
        self,
        session_id: str,
        commit_a: str,
        commit_b: str,
    ) -> dict[str, Any]:
        """Compute structural diff (added, removed, modified node IDs) between two commits."""
        async with self.db.session() as db_sess:
            ca = await db_sess.get(CommitRecord, commit_a)
            cb = await db_sess.get(CommitRecord, commit_b)
            if ca is None or ca.session_id != session_id:
                raise NotFoundError(f"Commit '{commit_a}' not found in session '{session_id}'")
            if cb is None or cb.session_id != session_id:
                raise NotFoundError(f"Commit '{commit_b}' not found in session '{session_id}'")

            state_a = await self._resolve_version_map_at_commit(db_sess, session_id, commit_a)
            state_b = await self._resolve_version_map_at_commit(db_sess, session_id, commit_b)

            added = sorted(set(state_b.keys()) - set(state_a.keys()))
            removed = sorted(set(state_a.keys()) - set(state_b.keys()))
            modified = sorted(
                nid for nid in (set(state_a.keys()) & set(state_b.keys())) if state_a[nid] != state_b[nid]
            )
            unchanged_count = len(set(state_a.keys()) & set(state_b.keys())) - len(modified)
            return {
                "session_id": session_id,
                "commit_a": commit_a,
                "commit_b": commit_b,
                "added": added,
                "removed": removed,
                "modified": modified,
                "unchanged_count": unchanged_count,
            }

    async def get_node_history(
        self,
        session_id: str,
        logical_node_id: str,
    ) -> list[Commit]:
        """Return commits in this session that touched logical_node_id (newest first, for Trace Back)."""
        async with self.db.session() as db_sess:
            await self._require_session(db_sess, session_id)
            commit_ids = (
                await db_sess.execute(
                    select(CommitDeltaRecord.commit_id)
                    .join(CommitRecord, CommitDeltaRecord.commit_id == CommitRecord.id)
                    .where(
                        CommitRecord.session_id == session_id,
                        CommitDeltaRecord.logical_node_id == logical_node_id,
                    )
                    .order_by(CommitRecord.timestamp.desc())
                )
            ).scalars().all()
            if not commit_ids:
                return []
            rows = (
                await db_sess.execute(select(CommitRecord).where(CommitRecord.id.in_(commit_ids)))
            ).scalars().all()
            by_id = {c.id: c for c in rows}
            return [await self._hydrate_commit(db_sess, by_id[cid]) for cid in commit_ids if cid in by_id]

    async def preview_rollback(
        self,
        session_id: str,
        target_commit_id: str,
        *,
        branch_name: str | None = None,
    ) -> dict[str, Any]:
        """Non-mutating preview showing what nodes will be added, restored, removed, or stay tombstoned."""
        async with self.db.session() as db_sess:
            sess_rec = await self._require_session(db_sess, session_id)
            target_branch_name = branch_name or sess_rec.active_branch
            branch_rec = await self._require_branch(db_sess, session_id, target_branch_name)
            current_head = branch_rec.head_commit_id

            target_commit = await db_sess.get(CommitRecord, target_commit_id)
            if target_commit is None or target_commit.session_id != session_id:
                raise NotFoundError(
                    f"Target commit '{target_commit_id}' not found in session '{session_id}'"
                )

            cur_state = await self._resolve_version_map_at_commit(db_sess, session_id, current_head)
            tgt_state = await self._resolve_version_map_at_commit(db_sess, session_id, target_commit_id)
            all_nids = sorted(set(cur_state.keys()) | set(tgt_state.keys()))

            destroyed: set[str] = set()
            if all_nids:
                key_rows = (
                    await db_sess.execute(
                        select(NodeKeyRecord.logical_node_id).where(
                            NodeKeyRecord.logical_node_id.in_(all_nids),
                            NodeKeyRecord.is_destroyed.is_(True),
                        )
                    )
                ).scalars().all()
                destroyed = set(key_rows)

            will_restore: list[str] = []
            will_remove: list[str] = []
            will_revert: list[str] = []
            will_stay_tombstoned: list[str] = []
            for nid in all_nids:
                if nid in destroyed:
                    will_stay_tombstoned.append(nid)
                    continue
                cv, tv = cur_state.get(nid), tgt_state.get(nid)
                if cv == tv:
                    continue
                if tv is None:
                    will_remove.append(nid)
                elif cv is None:
                    will_restore.append(nid)
                else:
                    will_revert.append(nid)

            return {
                "session_id": session_id,
                "branch": target_branch_name,
                "current_head_commit_id": current_head,
                "target_commit_id": target_commit_id,
                "will_restore": will_restore,
                "will_revert": will_revert,
                "will_remove": will_remove,
                "will_stay_tombstoned": will_stay_tombstoned,
            }

    # ------------------------------------------------------------------
    # Localized incremental updates
    # ------------------------------------------------------------------

    async def edit_node(
        self,
        session_id: str,
        logical_node_id: str,
        patch: MemoryNodeUpdate,
        *,
        branch_name: str | None = None,
        author: str = "system",
        rationale: str = "Localized incremental edit",
    ) -> IncrementalEditResult:
        """Edit a node and recompute ONLY that node and its ancestor chain summaries."""
        started = time.perf_counter()
        async with self.db.session() as db_sess:
            sess_rec = await self._require_session(db_sess, session_id)
            target_branch_name = branch_name or sess_rec.active_branch
            branch_rec = await self._require_branch(db_sess, session_id, target_branch_name)
            parent_commit_id = branch_rec.head_commit_id

            state = await self._resolve_version_map_at_commit(db_sess, session_id, parent_commit_id)
            if logical_node_id not in state:
                raise NotFoundError(
                    f"Node '{logical_node_id}' not found on branch '{target_branch_name}'"
                )

            all_recs = (
                await db_sess.execute(
                    select(MemoryNodeVersionRecord).where(
                        MemoryNodeVersionRecord.version_id.in_(list(state.values()))
                    )
                )
            ).scalars().all()
            by_nid: dict[str, MemoryNode] = {}
            rec_by_nid: dict[str, MemoryNodeVersionRecord] = {}
            for rec in all_recs:
                rec_by_nid[rec.logical_node_id] = rec
                by_nid[rec.logical_node_id] = await self._decode_version(db_sess, rec)

            target_node = by_nid[logical_node_id]
            if target_node.is_tombstoned:
                raise TombstonedNodeError(f"Cannot edit tombstoned node '{logical_node_id}'")

            new_parent_id = (
                patch.parent_node_id if patch.parent_node_id is not None else target_node.parent_node_id
            )
            if new_parent_id is not None and new_parent_id not in by_nid:
                raise NotFoundError(
                    f"Parent node '{new_parent_id}' not visible on branch '{target_branch_name}'"
                )

            # Build children adjacency map on this branch (read-only lookup)
            children_map: dict[str | None, list[str]] = {}
            for nid, node in by_nid.items():
                pid = new_parent_id if nid == logical_node_id else node.parent_node_id
                children_map.setdefault(pid, []).append(nid)

            commit_id = _new_id("cmt")
            now = _utcnow()
            commit_rec = CommitRecord(
                id=commit_id,
                session_id=session_id,
                branch_name=target_branch_name,
                topic_label=f"edit:{logical_node_id}",
                trigger_reason="incremental_edit",
                author=author,
                timestamp=now,
                is_rollback=False,
            )
            db_sess.add(commit_rec)
            await db_sess.flush()
            if parent_commit_id is not None:
                db_sess.add(
                    CommitParentRecord(commit_id=commit_id, parent_id=parent_commit_id, ordinal=0)
                )

            # Recompute edited node first
            new_content = patch.content if patch.content is not None else target_node.content
            new_facets = patch.facets if patch.facets is not None else target_node.facets
            if patch.summary is not None:
                new_summary = patch.summary
            else:
                direct_children = [by_nid[cid] for cid in children_map.get(logical_node_id, [])]
                new_summary = await self.summarizer.summarize_node(
                    new_content, new_facets, direct_children
                )

            target_key = await db_sess.get(NodeKeyRecord, logical_node_id)
            if target_key is None or target_key.is_destroyed or target_key.key_material is None:
                raise TombstonedNodeError(f"Encryption key destroyed for node '{logical_node_id}'")

            edited_rec = await self._create_encrypted_version(
                db_sess,
                session_id=session_id,
                logical_node_id=logical_node_id,
                commit_id=commit_id,
                key_material=target_key.key_material,
                parent_node_id=new_parent_id,
                content=new_content,
                summary=new_summary,
                tier=patch.tier if patch.tier is not None else target_node.tier,
                facets=new_facets,
                confidence=patch.confidence if patch.confidence is not None else target_node.confidence,
                source_link=patch.source_link if patch.source_link is not None else target_node.source_link,
                trust_level=patch.trust_level if patch.trust_level is not None else target_node.trust_level,
                retention_policy=(
                    patch.retention_policy
                    if patch.retention_policy is not None
                    else target_node.retention_policy
                ),
                status=patch.status if patch.status is not None else target_node.status,
                extra_views=patch.extra_views if patch.extra_views is not None else target_node.extra_views,
                created_at=now,
            )
            await db_sess.flush()
            updated_target_node = await self._decode_version(db_sess, edited_rec)
            by_nid[logical_node_id] = updated_target_node

            deltas: list[NodeDelta] = [
                NodeDelta(
                    logical_node_id=logical_node_id,
                    op=DeltaOp.UPDATE,
                    prev_version_id=rec_by_nid[logical_node_id].version_id,
                    new_version_id=edited_rec.version_id,
                )
            ]
            db_sess.add(
                CommitDeltaRecord(
                    id=_new_id("dlt"),
                    commit_id=commit_id,
                    logical_node_id=logical_node_id,
                    op=DeltaOp.UPDATE.value,
                    prev_version_id=rec_by_nid[logical_node_id].version_id,
                    new_version_id=edited_rec.version_id,
                )
            )
            await self._append_audit(
                db_sess,
                session_id=session_id,
                commit_id=commit_id,
                logical_node_id=logical_node_id,
                branch_name=target_branch_name,
                actor=author,
                action="NODE_EDIT",
                decision=AuditDecision.ACCEPTED,
                rationale=rationale,
                source_link=updated_target_node.source_link,
                before_hash=self._combine_hashes(rec_by_nid[logical_node_id]),
                after_hash=self._combine_hashes(edited_rec),
            )

            recomputed_ids = [logical_node_id]
            seen_ancestors: set[str] = {logical_node_id}
            cursor_parent = new_parent_id
            hierarchy_depth = 0

            # Walk strictly upward through ancestor chain
            while cursor_parent is not None:
                if cursor_parent in seen_ancestors:
                    raise ConflictError(f"Cycle detected in node hierarchy at '{cursor_parent}'")
                seen_ancestors.add(cursor_parent)
                hierarchy_depth += 1

                anc_node = by_nid.get(cursor_parent)
                if anc_node is None:
                    raise NotFoundError(f"Ancestor node '{cursor_parent}' missing from branch")
                if anc_node.is_tombstoned:
                    cursor_parent = anc_node.parent_node_id
                    continue

                anc_key = await db_sess.get(NodeKeyRecord, cursor_parent)
                if anc_key is None or anc_key.is_destroyed or anc_key.key_material is None:
                    cursor_parent = anc_node.parent_node_id
                    continue

                anc_children = [by_nid[cid] for cid in children_map.get(cursor_parent, [])]
                recomputed_summary = await self.summarizer.summarize_node(
                    anc_node.content, anc_node.facets, anc_children
                )
                anc_prev_rec = rec_by_nid[cursor_parent]
                anc_new_rec = await self._create_encrypted_version(
                    db_sess,
                    session_id=session_id,
                    logical_node_id=cursor_parent,
                    commit_id=commit_id,
                    key_material=anc_key.key_material,
                    parent_node_id=anc_node.parent_node_id,
                    content=anc_node.content,
                    summary=recomputed_summary,
                    tier=anc_node.tier,
                    facets=anc_node.facets,
                    confidence=anc_node.confidence,
                    source_link=anc_node.source_link,
                    trust_level=anc_node.trust_level,
                    retention_policy=anc_node.retention_policy,
                    status=anc_node.status,
                    extra_views=anc_node.extra_views,
                    created_at=now,
                )
                by_nid[cursor_parent] = await self._decode_version(db_sess, anc_new_rec)
                recomputed_ids.append(cursor_parent)
                await db_sess.flush()
                deltas.append(
                    NodeDelta(
                        logical_node_id=cursor_parent,
                        op=DeltaOp.UPDATE,
                        prev_version_id=anc_prev_rec.version_id,
                        new_version_id=anc_new_rec.version_id,
                    )
                )
                db_sess.add(
                    CommitDeltaRecord(
                        id=_new_id("dlt"),
                        commit_id=commit_id,
                        logical_node_id=cursor_parent,
                        op=DeltaOp.UPDATE.value,
                        prev_version_id=anc_prev_rec.version_id,
                        new_version_id=anc_new_rec.version_id,
                    )
                )
                await self._append_audit(
                    db_sess,
                    session_id=session_id,
                    commit_id=commit_id,
                    logical_node_id=cursor_parent,
                    branch_name=target_branch_name,
                    actor=author,
                    action="ANCESTOR_SUMMARY_RECOMPUTE",
                    decision=AuditDecision.ACCEPTED,
                    rationale=f"Incremental summary propagation from edited node '{logical_node_id}'",
                    source_link=anc_node.source_link,
                    before_hash=self._combine_hashes(anc_prev_rec),
                    after_hash=self._combine_hashes(anc_new_rec),
                )
                cursor_parent = anc_node.parent_node_id

            branch_rec.head_commit_id = commit_id
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            commit_obj = Commit(
                id=commit_id,
                session_id=session_id,
                parent_ids=[parent_commit_id] if parent_commit_id else [],
                branch=target_branch_name,
                topic_label=commit_rec.topic_label,
                trigger_reason=commit_rec.trigger_reason,
                node_deltas=deltas,
                author=author,
                timestamp=now,
                is_rollback=False,
            )
            metrics = UpdateCostMetrics(
                edited_node_id=logical_node_id,
                nodes_recomputed=len(recomputed_ids),
                total_nodes_in_branch=len(state),
                hierarchy_depth=hierarchy_depth,
                recomputed_node_ids=recomputed_ids,
                elapsed_ms=round(elapsed_ms, 3),
            )
            return IncrementalEditResult(
                commit=commit_obj,
                updated_node=updated_target_node,
                metrics=metrics,
            )

    # ------------------------------------------------------------------
    # Three-way DAG Merge with facet conflict detection
    # ------------------------------------------------------------------

    async def merge(
        self,
        session_id: str,
        source_branch: str,
        target_branch: str,
        *,
        policy: ConflictResolutionPolicy = ConflictResolutionPolicy.FAIL,
        resolutions: Sequence[ManualConflictResolution] = (),
        author: str = "system",
        rationale: str | None = None,
        dry_run: bool = False,
    ) -> MergeResult:
        """Merge source_branch into target_branch using 3-way LCA diffing and facet conflict checks."""
        async with self.db.session() as db_sess:
            await self._require_session(db_sess, session_id)
            ours_branch = await self._require_branch(db_sess, session_id, target_branch)
            theirs_branch = await self._require_branch(db_sess, session_id, source_branch)

            ours_head = ours_branch.head_commit_id
            theirs_head = theirs_branch.head_commit_id
            if ours_head is None or theirs_head is None:
                raise ConflictError("Cannot merge empty branch without commits")

            lca_id = await self._find_lca(db_sess, ours_head, theirs_head)
            base_state = await self._resolve_version_map_at_commit(db_sess, session_id, lca_id)
            ours_state = await self._resolve_version_map_at_commit(db_sess, session_id, ours_head)
            theirs_state = await self._resolve_version_map_at_commit(db_sess, session_id, theirs_head)

            all_vids = set(base_state.values()) | set(ours_state.values()) | set(theirs_state.values())
            recs_by_vid: dict[str, MemoryNodeVersionRecord] = {}
            nodes_by_vid: dict[str, MemoryNode] = {}
            if all_vids:
                rows = (
                    await db_sess.execute(
                        select(MemoryNodeVersionRecord).where(
                            MemoryNodeVersionRecord.version_id.in_(list(all_vids))
                        )
                    )
                ).scalars().all()
                for r in rows:
                    recs_by_vid[r.version_id] = r
                    nodes_by_vid[r.version_id] = await self._decode_version(db_sess, r)

            res_map: dict[tuple[str, str | None], ManualConflictResolution] = {
                (r.logical_node_id, r.facet_key): r for r in resolutions
            }

            conflicts: list[MergeConflict] = []
            # Map of logical_node_id -> ("reuse", vid) | ("create", MemoryNode) | ("delete", prev_vid)
            planned_changes: dict[str, tuple[str, Any]] = {}

            all_node_ids = sorted(set(base_state.keys()) | set(ours_state.keys()) | set(theirs_state.keys()))
            for nid in all_node_ids:
                b_vid = base_state.get(nid)
                o_vid = ours_state.get(nid)
                t_vid = theirs_state.get(nid)

                if o_vid == t_vid:
                    continue
                if o_vid == b_vid and t_vid != b_vid:
                    # Only theirs changed
                    if t_vid is None:
                        planned_changes[nid] = ("delete", o_vid)
                    else:
                        planned_changes[nid] = ("reuse", t_vid)
                    continue
                if t_vid == b_vid and o_vid != b_vid:
                    # Only ours changed -> keep ours (already in ours_state)
                    continue

                # Both sides changed relative to base
                if o_vid is None or t_vid is None:
                    # Delete vs modify conflict
                    conflict = MergeConflict(
                        logical_node_id=nid,
                        conflict_type="delete_modify_conflict",
                        facet_key=None,
                        base_value=nodes_by_vid[b_vid].content if b_vid else None,
                        ours_value=nodes_by_vid[o_vid].content if o_vid else None,
                        theirs_value=nodes_by_vid[t_vid].content if t_vid else None,
                        reason=f"Node '{nid}' deleted on one branch and modified on the other",
                    )
                    resolved = self._resolve_delete_modify(conflict, o_vid, t_vid, policy, res_map)
                    if resolved is None:
                        conflicts.append(conflict)
                    elif resolved != ("keep_ours", None):
                        planned_changes[nid] = resolved
                    continue

                o_node = nodes_by_vid[o_vid]
                t_node = nodes_by_vid[t_vid]
                b_node = nodes_by_vid[b_vid] if b_vid else None

                # If either side tombstoned the node, tombstone state takes precedence
                if o_node.is_tombstoned:
                    continue
                if t_node.is_tombstoned:
                    planned_changes[nid] = ("reuse", t_vid)
                    continue

                # Check content conflict
                b_content = b_node.content if b_node else None
                merged_content = o_node.content
                content_unresolved = False
                if o_node.content != t_node.content:
                    if b_content is not None and o_node.content == b_content:
                        merged_content = t_node.content
                    elif b_content is not None and t_node.content == b_content:
                        merged_content = o_node.content
                    else:
                        c_conflict = MergeConflict(
                            logical_node_id=nid,
                            conflict_type="content_conflict",
                            facet_key=None,
                            base_value=b_content,
                            ours_value=o_node.content,
                            theirs_value=t_node.content,
                            reason=f"Concurrent content edits on node '{nid}'",
                        )
                        if policy == ConflictResolutionPolicy.KEEP_OURS:
                            merged_content = o_node.content
                        elif policy == ConflictResolutionPolicy.KEEP_THEIRS:
                            merged_content = t_node.content
                        elif policy == ConflictResolutionPolicy.MANUAL:
                            manual = res_map.get((nid, None))
                            if manual is None:
                                conflicts.append(c_conflict)
                                content_unresolved = True
                            elif manual.resolved_content is not None:
                                merged_content = manual.resolved_content
                            elif manual.use_side == "ours":
                                merged_content = o_node.content
                            elif manual.use_side == "theirs":
                                merged_content = t_node.content
                            else:
                                merged_content = manual.resolved_value
                        else:
                            conflicts.append(c_conflict)
                            content_unresolved = True

                # 3-way check on facets
                b_facets = b_node.facets if b_node else {}
                o_facets = o_node.facets
                t_facets = t_node.facets
                merged_facets: dict[str, Any] = {}
                all_keys = sorted(set(b_facets.keys()) | set(o_facets.keys()) | set(t_facets.keys()))
                facet_unresolved = False

                _MISSING = object()
                for key in all_keys:
                    bv = b_facets.get(key, _MISSING)
                    ov = o_facets.get(key, _MISSING)
                    tv = t_facets.get(key, _MISSING)

                    if ov == tv:
                        if ov is not _MISSING:
                            merged_facets[key] = ov
                    elif ov == bv:
                        if tv is not _MISSING:
                            merged_facets[key] = tv
                    elif tv == bv:
                        if ov is not _MISSING:
                            merged_facets[key] = ov
                    else:
                        f_conflict = MergeConflict(
                            logical_node_id=nid,
                            conflict_type="facet_conflict",
                            facet_key=key,
                            base_value=None if bv is _MISSING else bv,
                            ours_value=None if ov is _MISSING else ov,
                            theirs_value=None if tv is _MISSING else tv,
                            reason=f"Facet '{key}' modified differently on '{target_branch}' and '{source_branch}'",
                        )
                        if policy == ConflictResolutionPolicy.KEEP_OURS:
                            if ov is not _MISSING:
                                merged_facets[key] = ov
                        elif policy == ConflictResolutionPolicy.KEEP_THEIRS:
                            if tv is not _MISSING:
                                merged_facets[key] = tv
                        elif policy == ConflictResolutionPolicy.MANUAL:
                            manual = res_map.get((nid, key))
                            if manual is None:
                                conflicts.append(f_conflict)
                                facet_unresolved = True
                            elif manual.use_side == "ours":
                                if ov is not _MISSING:
                                    merged_facets[key] = ov
                            elif manual.use_side == "theirs":
                                if tv is not _MISSING:
                                    merged_facets[key] = tv
                            elif manual.resolved_value is not None:
                                merged_facets[key] = manual.resolved_value
                        else:
                            conflicts.append(f_conflict)
                            facet_unresolved = True

                if content_unresolved or facet_unresolved:
                    continue

                # Check if result cleanly matches ours or theirs to maximize structural sharing
                if merged_content == o_node.content and merged_facets == o_node.facets:
                    continue
                if merged_content == t_node.content and merged_facets == t_node.facets:
                    planned_changes[nid] = ("reuse", t_vid)
                    continue

                planned_changes[nid] = (
                    "synthesize",
                    {
                        "base": o_node,
                        "content": merged_content,
                        "facets": merged_facets,
                        "confidence": max(o_node.confidence, t_node.confidence),
                    },
                )

            if dry_run:
                # Detection only: report conflicts without committing or auditing.
                return MergeResult(
                    merged=not conflicts,
                    source_branch=source_branch,
                    target_branch=target_branch,
                    base_commit_id=lca_id,
                    commit=None,
                    conflicts=conflicts,
                )

            if conflicts:
                await self._append_audit(
                    db_sess,
                    session_id=session_id,
                    commit_id=ours_head,
                    branch_name=target_branch,
                    actor=author,
                    action="MERGE_CONFLICT",
                    decision=AuditDecision.CONFLICT_HELD,
                    rationale=f"Merge '{source_branch}' -> '{target_branch}' held due to {len(conflicts)} conflict(s)",
                    before_hash=self.crypto.hash_text(ours_head),
                    after_hash=self.crypto.hash_text(theirs_head),
                    metadata={"conflicts": [c.model_dump() for c in conflicts]},
                )
                return MergeResult(
                    merged=False,
                    source_branch=source_branch,
                    target_branch=target_branch,
                    base_commit_id=lca_id,
                    commit=None,
                    conflicts=conflicts,
                )

            # Create 2-parent merge commit
            commit_id = _new_id("cmt")
            now = _utcnow()
            merge_commit = CommitRecord(
                id=commit_id,
                session_id=session_id,
                branch_name=target_branch,
                topic_label=f"merge:{source_branch}->{target_branch}",
                trigger_reason="branch_merge",
                author=author,
                timestamp=now,
                is_rollback=False,
            )
            db_sess.add(merge_commit)
            await db_sess.flush()
            db_sess.add(CommitParentRecord(commit_id=commit_id, parent_id=ours_head, ordinal=0))
            if theirs_head != ours_head:
                db_sess.add(CommitParentRecord(commit_id=commit_id, parent_id=theirs_head, ordinal=1))

            deltas: list[NodeDelta] = []
            for nid, (kind, payload) in sorted(planned_changes.items()):
                prev_vid = ours_state.get(nid)
                if kind == "delete":
                    deltas.append(
                        NodeDelta(
                            logical_node_id=nid,
                            op=DeltaOp.DELETE,
                            prev_version_id=prev_vid,
                            new_version_id=None,
                        )
                    )
                    db_sess.add(
                        CommitDeltaRecord(
                            id=_new_id("dlt"),
                            commit_id=commit_id,
                            logical_node_id=nid,
                            op=DeltaOp.DELETE.value,
                            prev_version_id=prev_vid,
                            new_version_id=None,
                        )
                    )
                    await self._append_audit(
                        db_sess,
                        session_id=session_id,
                        commit_id=commit_id,
                        logical_node_id=nid,
                        branch_name=target_branch,
                        actor=author,
                        action="MERGE_DELETE",
                        decision=AuditDecision.RESOLVED,
                        rationale=rationale or f"Merged deletion from '{source_branch}'",
                        before_hash=self._combine_hashes(recs_by_vid[prev_vid]) if prev_vid else None,
                        after_hash=None,
                    )
                elif kind == "reuse":
                    new_vid = payload
                    op = DeltaOp.ADD if prev_vid is None else DeltaOp.UPDATE
                    deltas.append(
                        NodeDelta(
                            logical_node_id=nid,
                            op=op,
                            prev_version_id=prev_vid,
                            new_version_id=new_vid,
                        )
                    )
                    db_sess.add(
                        CommitDeltaRecord(
                            id=_new_id("dlt"),
                            commit_id=commit_id,
                            logical_node_id=nid,
                            op=op.value,
                            prev_version_id=prev_vid,
                            new_version_id=new_vid,
                        )
                    )
                    await self._append_audit(
                        db_sess,
                        session_id=session_id,
                        commit_id=commit_id,
                        logical_node_id=nid,
                        branch_name=target_branch,
                        actor=author,
                        action="MERGE_APPLY",
                        decision=AuditDecision.RESOLVED if policy != ConflictResolutionPolicy.FAIL else AuditDecision.ACCEPTED,
                        rationale=rationale or f"Merged node '{nid}' from '{source_branch}' via structural sharing",
                        source_link=nodes_by_vid[new_vid].source_link,
                        before_hash=self._combine_hashes(recs_by_vid[prev_vid]) if prev_vid else None,
                        after_hash=self._combine_hashes(recs_by_vid[new_vid]),
                    )
                elif kind == "synthesize":
                    base_node: MemoryNode = payload["base"]
                    key_rec = await db_sess.get(NodeKeyRecord, nid)
                    if key_rec is None or key_rec.is_destroyed or key_rec.key_material is None:
                        raise TombstonedNodeError(f"Key missing or destroyed for '{nid}'")
                    new_summary = await self.summarizer.summarize_node(
                        payload["content"], payload["facets"], ()
                    )
                    new_rec = await self._create_encrypted_version(
                        db_sess,
                        session_id=session_id,
                        logical_node_id=nid,
                        commit_id=commit_id,
                        key_material=key_rec.key_material,
                        parent_node_id=base_node.parent_node_id,
                        content=payload["content"],
                        summary=new_summary,
                        tier=base_node.tier,
                        facets=payload["facets"],
                        confidence=payload["confidence"],
                        source_link=base_node.source_link,
                        trust_level=base_node.trust_level,
                        retention_policy=base_node.retention_policy,
                        status=base_node.status,
                        extra_views=base_node.extra_views,
                        created_at=now,
                    )
                    op = DeltaOp.ADD if prev_vid is None else DeltaOp.UPDATE
                    deltas.append(
                        NodeDelta(
                            logical_node_id=nid,
                            op=op,
                            prev_version_id=prev_vid,
                            new_version_id=new_rec.version_id,
                        )
                    )
                    await db_sess.flush()
                    db_sess.add(
                        CommitDeltaRecord(
                            id=_new_id("dlt"),
                            commit_id=commit_id,
                            logical_node_id=nid,
                            op=op.value,
                            prev_version_id=prev_vid,
                            new_version_id=new_rec.version_id,
                        )
                    )
                    await self._append_audit(
                        db_sess,
                        session_id=session_id,
                        commit_id=commit_id,
                        logical_node_id=nid,
                        branch_name=target_branch,
                        actor=author,
                        action="MERGE_SYNTHESIZE",
                        decision=AuditDecision.RESOLVED,
                        rationale=rationale or f"Merged '{source_branch}' into '{target_branch}' with policy '{policy.value}'",
                        source_link=base_node.source_link,
                        before_hash=self._combine_hashes(recs_by_vid[prev_vid]) if prev_vid else None,
                        after_hash=self._combine_hashes(new_rec),
                    )

            ours_branch.head_commit_id = commit_id
            parent_ids = [ours_head] + ([theirs_head] if theirs_head != ours_head else [])
            return MergeResult(
                merged=True,
                source_branch=source_branch,
                target_branch=target_branch,
                base_commit_id=lca_id,
                commit=Commit(
                    id=commit_id,
                    session_id=session_id,
                    parent_ids=parent_ids,
                    branch=target_branch,
                    topic_label=merge_commit.topic_label,
                    trigger_reason=merge_commit.trigger_reason,
                    node_deltas=deltas,
                    author=author,
                    timestamp=now,
                    is_rollback=False,
                ),
                conflicts=[],
            )

    def _resolve_delete_modify(
        self,
        conflict: MergeConflict,
        ours_vid: str | None,
        theirs_vid: str | None,
        policy: ConflictResolutionPolicy,
        res_map: dict[tuple[str, str | None], ManualConflictResolution],
    ) -> tuple[str, Any] | None:
        if policy == ConflictResolutionPolicy.KEEP_OURS:
            return ("keep_ours", None)
        if policy == ConflictResolutionPolicy.KEEP_THEIRS:
            return ("delete", ours_vid) if theirs_vid is None else ("reuse", theirs_vid)
        if policy == ConflictResolutionPolicy.MANUAL:
            manual = res_map.get((conflict.logical_node_id, None))
            if manual is None:
                return None
            if manual.use_side == "ours":
                return ("keep_ours", None)
            if manual.use_side == "theirs":
                return ("delete", ours_vid) if theirs_vid is None else ("reuse", theirs_vid)
        return None

    # ------------------------------------------------------------------
    # State-preserving rollback
    # ------------------------------------------------------------------

    async def rollback(
        self,
        session_id: str,
        target_commit_id: str,
        *,
        branch_name: str | None = None,
        author: str = "system",
        rationale: str = "State-preserving rollback",
    ) -> Commit:
        """Create a NEW commit on the branch that restores state to target_commit_id (preserving history)."""
        async with self.db.session() as db_sess:
            sess_rec = await self._require_session(db_sess, session_id)
            target_branch_name = branch_name or sess_rec.active_branch
            branch_rec = await self._require_branch(db_sess, session_id, target_branch_name)
            current_head = branch_rec.head_commit_id

            target_commit = await db_sess.get(CommitRecord, target_commit_id)
            if target_commit is None or target_commit.session_id != session_id:
                raise NotFoundError(f"Target commit '{target_commit_id}' not found in session '{session_id}'")

            current_state = await self._resolve_version_map_at_commit(db_sess, session_id, current_head)
            target_state = await self._resolve_version_map_at_commit(db_sess, session_id, target_commit_id)

            commit_id = _new_id("cmt")
            now = _utcnow()
            rb_commit = CommitRecord(
                id=commit_id,
                session_id=session_id,
                branch_name=target_branch_name,
                topic_label=f"rollback:{target_commit_id}",
                trigger_reason="rollback",
                author=author,
                timestamp=now,
                is_rollback=True,
                rollback_target_commit_id=target_commit_id,
            )
            db_sess.add(rb_commit)
            await db_sess.flush()
            if current_head is not None:
                db_sess.add(CommitParentRecord(commit_id=commit_id, parent_id=current_head, ordinal=0))

            # Check destroyed keys so crypto-shredded nodes can NEVER be resurrected by rollback
            all_nids = sorted(set(current_state.keys()) | set(target_state.keys()))
            destroyed_nids: set[str] = set()
            if all_nids:
                key_rows = (
                    await db_sess.execute(
                        select(NodeKeyRecord).where(
                            NodeKeyRecord.logical_node_id.in_(all_nids),
                            NodeKeyRecord.is_destroyed.is_(True),
                        )
                    )
                ).scalars().all()
                destroyed_nids = {k.logical_node_id for k in key_rows}

            deltas: list[NodeDelta] = []
            for nid in all_nids:
                cur_vid = current_state.get(nid)
                tgt_vid = target_state.get(nid)

                if nid in destroyed_nids:
                    # Keep tombstoned; never restore pre-purge version
                    if cur_vid is not None:
                        cur_rec = await db_sess.get(MemoryNodeVersionRecord, cur_vid)
                        if cur_rec and cur_rec.status == NodeStatus.TOMBSTONED.value:
                            continue
                    # If target had a non-tombstone version, emit tombstone placeholder instead
                    if tgt_vid is not None:
                        tgt_rec = await db_sess.get(MemoryNodeVersionRecord, tgt_vid)
                        tomb_rec = await self._create_tombstone_version(
                            db_sess,
                            session_id=session_id,
                            logical_node_id=nid,
                            commit_id=commit_id,
                            parent_node_id=tgt_rec.parent_node_id if tgt_rec else None,
                            tier=MemoryTier(tgt_rec.tier) if tgt_rec else MemoryTier.ARCHIVE,
                            trust_level=TrustLevel(tgt_rec.trust_level) if tgt_rec else TrustLevel.USER,
                            source_link=tgt_rec.source_link if tgt_rec else None,
                            created_at=now,
                        )
                        await db_sess.flush()
                        deltas.append(
                            NodeDelta(
                                logical_node_id=nid,
                                op=DeltaOp.TOMBSTONE,
                                prev_version_id=cur_vid,
                                new_version_id=tomb_rec.version_id,
                            )
                        )
                        db_sess.add(
                            CommitDeltaRecord(
                                id=_new_id("dlt"),
                                commit_id=commit_id,
                                logical_node_id=nid,
                                op=DeltaOp.TOMBSTONE.value,
                                prev_version_id=cur_vid,
                                new_version_id=tomb_rec.version_id,
                            )
                        )
                    continue

                if cur_vid == tgt_vid:
                    continue

                if tgt_vid is None and cur_vid is not None:
                    deltas.append(
                        NodeDelta(
                            logical_node_id=nid,
                            op=DeltaOp.DELETE,
                            prev_version_id=cur_vid,
                            new_version_id=None,
                        )
                    )
                    db_sess.add(
                        CommitDeltaRecord(
                            id=_new_id("dlt"),
                            commit_id=commit_id,
                            logical_node_id=nid,
                            op=DeltaOp.DELETE.value,
                            prev_version_id=cur_vid,
                            new_version_id=None,
                        )
                    )
                elif tgt_vid is not None:
                    op = DeltaOp.ADD if cur_vid is None else DeltaOp.UPDATE
                    deltas.append(
                        NodeDelta(
                            logical_node_id=nid,
                            op=op,
                            prev_version_id=cur_vid,
                            new_version_id=tgt_vid,
                        )
                    )
                    db_sess.add(
                        CommitDeltaRecord(
                            id=_new_id("dlt"),
                            commit_id=commit_id,
                            logical_node_id=nid,
                            op=op.value,
                            prev_version_id=cur_vid,
                            new_version_id=tgt_vid,
                        )
                    )

            branch_rec.head_commit_id = commit_id
            await self._append_audit(
                db_sess,
                session_id=session_id,
                commit_id=commit_id,
                branch_name=target_branch_name,
                actor=author,
                action="ROLLBACK",
                decision=AuditDecision.ROLLED_BACK,
                rationale=rationale,
                before_hash=self.crypto.hash_text(current_head or ""),
                after_hash=self.crypto.hash_text(target_commit_id),
                metadata={"target_commit_id": target_commit_id, "delta_count": len(deltas)},
            )
            return Commit(
                id=commit_id,
                session_id=session_id,
                parent_ids=[current_head] if current_head else [],
                branch=target_branch_name,
                topic_label=rb_commit.topic_label,
                trigger_reason="rollback",
                node_deltas=deltas,
                author=author,
                timestamp=now,
                is_rollback=True,
                rollback_target_commit_id=target_commit_id,
            )

    # ------------------------------------------------------------------
    # Tombstoning & Crypto-shredding
    # ------------------------------------------------------------------

    async def purge_node(
        self,
        session_id: str,
        logical_node_id: str,
        *,
        branch_name: str | None = None,
        actor: str = "system",
        rationale: str = "Selective crypto-shredding purge",
        source_link: str | None = None,
    ) -> TombstonePurgeResult:
        """Replace node content with a tombstone and destroy its per-node encryption key."""
        async with self.db.session() as db_sess:
            sess_rec = await self._require_session(db_sess, session_id)
            target_branch_name = branch_name or sess_rec.active_branch
            branch_rec = await self._require_branch(db_sess, session_id, target_branch_name)
            parent_commit_id = branch_rec.head_commit_id

            state = await self._resolve_version_map_at_commit(db_sess, session_id, parent_commit_id)
            prev_vid = state.get(logical_node_id)
            if prev_vid is None:
                raise NotFoundError(
                    f"Node '{logical_node_id}' not found on branch '{target_branch_name}'"
                )

            all_recs = (
                await db_sess.execute(
                    select(MemoryNodeVersionRecord).where(
                        MemoryNodeVersionRecord.version_id.in_(list(state.values()))
                    )
                )
            ).scalars().all()
            rec_by_nid = {r.logical_node_id: r for r in all_recs}
            prev_rec = rec_by_nid[logical_node_id]
            before_hash = self._combine_hashes(prev_rec)

            # 1. Destroy per-node encryption key (crypto-shredding)
            now = _utcnow()
            key_rec = await db_sess.get(NodeKeyRecord, logical_node_id)
            key_destroyed = False
            if key_rec is not None:
                key_rec.key_material = None
                key_rec.is_destroyed = True
                key_rec.destroyed_at = now
                key_destroyed = True

            # 2. Record TOMBSTONE commit preserving graph shape (logical_node_id & parent_node_id)
            commit_id = _new_id("cmt")
            commit_rec = CommitRecord(
                id=commit_id,
                session_id=session_id,
                branch_name=target_branch_name,
                topic_label=f"tombstone:{logical_node_id}",
                trigger_reason="crypto_shred_purge",
                author=actor,
                timestamp=now,
                is_rollback=False,
            )
            db_sess.add(commit_rec)
            await db_sess.flush()
            if parent_commit_id is not None:
                db_sess.add(CommitParentRecord(commit_id=commit_id, parent_id=parent_commit_id, ordinal=0))

            tomb_rec = await self._create_tombstone_version(
                db_sess,
                session_id=session_id,
                logical_node_id=logical_node_id,
                commit_id=commit_id,
                parent_node_id=prev_rec.parent_node_id,
                tier=MemoryTier(prev_rec.tier),
                trust_level=TrustLevel(prev_rec.trust_level),
                source_link=source_link or prev_rec.source_link,
                created_at=now,
            )
            await db_sess.flush()

            deltas: list[NodeDelta] = [
                NodeDelta(
                    logical_node_id=logical_node_id,
                    op=DeltaOp.TOMBSTONE,
                    prev_version_id=prev_vid,
                    new_version_id=tomb_rec.version_id,
                )
            ]
            db_sess.add(
                CommitDeltaRecord(
                    id=_new_id("dlt"),
                    commit_id=commit_id,
                    logical_node_id=logical_node_id,
                    op=DeltaOp.TOMBSTONE.value,
                    prev_version_id=prev_vid,
                    new_version_id=tomb_rec.version_id,
                )
            )
            await self._append_audit(
                db_sess,
                session_id=session_id,
                commit_id=commit_id,
                logical_node_id=logical_node_id,
                branch_name=target_branch_name,
                actor=actor,
                action="TOMBSTONE_PURGE",
                decision=AuditDecision.PURGED,
                rationale=rationale,
                source_link=source_link or prev_rec.source_link,
                before_hash=before_hash,
                after_hash=self._combine_hashes(tomb_rec),
                metadata={"key_destroyed": key_destroyed},
            )

            # 3. Scrub ancestor summaries on this branch so purged facts do not linger in parent summaries
            by_nid: dict[str, MemoryNode] = {}
            for r in all_recs:
                by_nid[r.logical_node_id] = await self._decode_version(db_sess, r)
            by_nid[logical_node_id] = await self._decode_version(db_sess, tomb_rec)

            children_map: dict[str | None, list[str]] = {}
            for nid, node in by_nid.items():
                children_map.setdefault(node.parent_node_id, []).append(nid)

            recomputed_ancestors: list[str] = []
            seen: set[str] = {logical_node_id}
            cursor_parent = prev_rec.parent_node_id
            while cursor_parent is not None and cursor_parent not in seen:
                seen.add(cursor_parent)
                anc_node = by_nid.get(cursor_parent)
                if anc_node is None or anc_node.is_tombstoned:
                    cursor_parent = anc_node.parent_node_id if anc_node else None
                    continue
                anc_key = await db_sess.get(NodeKeyRecord, cursor_parent)
                if anc_key is None or anc_key.is_destroyed or anc_key.key_material is None:
                    cursor_parent = anc_node.parent_node_id
                    continue
                anc_children = [by_nid[cid] for cid in children_map.get(cursor_parent, [])]
                scrubbed_summary = await self.summarizer.summarize_node(
                    anc_node.content, anc_node.facets, anc_children
                )
                anc_prev = rec_by_nid[cursor_parent]
                anc_new = await self._create_encrypted_version(
                    db_sess,
                    session_id=session_id,
                    logical_node_id=cursor_parent,
                    commit_id=commit_id,
                    key_material=anc_key.key_material,
                    parent_node_id=anc_node.parent_node_id,
                    content=anc_node.content,
                    summary=scrubbed_summary,
                    tier=anc_node.tier,
                    facets=anc_node.facets,
                    confidence=anc_node.confidence,
                    source_link=anc_node.source_link,
                    trust_level=anc_node.trust_level,
                    retention_policy=anc_node.retention_policy,
                    status=anc_node.status,
                    extra_views=anc_node.extra_views,
                    created_at=now,
                )
                by_nid[cursor_parent] = await self._decode_version(db_sess, anc_new)
                recomputed_ancestors.append(cursor_parent)
                await db_sess.flush()
                deltas.append(
                    NodeDelta(
                        logical_node_id=cursor_parent,
                        op=DeltaOp.UPDATE,
                        prev_version_id=anc_prev.version_id,
                        new_version_id=anc_new.version_id,
                    )
                )
                db_sess.add(
                    CommitDeltaRecord(
                        id=_new_id("dlt"),
                        commit_id=commit_id,
                        logical_node_id=cursor_parent,
                        op=DeltaOp.UPDATE.value,
                        prev_version_id=anc_prev.version_id,
                        new_version_id=anc_new.version_id,
                    )
                )
                await self._append_audit(
                    db_sess,
                    session_id=session_id,
                    commit_id=commit_id,
                    logical_node_id=cursor_parent,
                    branch_name=target_branch_name,
                    actor=actor,
                    action="ANCESTOR_SUMMARY_SCRUB",
                    decision=AuditDecision.PURGED,
                    rationale=f"Scrubbed purged child '{logical_node_id}' from ancestor summary",
                    source_link=anc_node.source_link,
                    before_hash=self._combine_hashes(anc_prev),
                    after_hash=self._combine_hashes(anc_new),
                )
                cursor_parent = anc_node.parent_node_id

            branch_rec.head_commit_id = commit_id
            commit_obj = Commit(
                id=commit_id,
                session_id=session_id,
                parent_ids=[parent_commit_id] if parent_commit_id else [],
                branch=target_branch_name,
                topic_label=commit_rec.topic_label,
                trigger_reason=commit_rec.trigger_reason,
                node_deltas=deltas,
                author=actor,
                timestamp=now,
                is_rollback=False,
            )
            return TombstonePurgeResult(
                logical_node_id=logical_node_id,
                commit=commit_obj,
                key_destroyed=key_destroyed,
                recomputed_ancestors=recomputed_ancestors,
            )

    async def is_node_key_destroyed(self, logical_node_id: str) -> bool:
        """Check whether a node's per-node encryption key has been crypto-shredded."""
        async with self.db.session() as db_sess:
            key_rec = await db_sess.get(NodeKeyRecord, logical_node_id)
            if key_rec is None:
                return False
            return key_rec.is_destroyed or key_rec.key_material is None

    # ------------------------------------------------------------------
    # Append-only Audit Log Queries
    # ------------------------------------------------------------------

    async def log_audit_event(
        self,
        session_id: str,
        *,
        actor: str,
        action: str,
        decision: AuditDecision,
        rationale: str,
        commit_id: str | None = None,
        logical_node_id: str | None = None,
        branch_name: str | None = None,
        source_link: str | None = None,
        before_hash: str | None = None,
        after_hash: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Append a custom audit record (used by Part B intelligence & Part C privacy layers)."""
        async with self.db.session() as db_sess:
            await self._require_session(db_sess, session_id)
            await self._append_audit(
                db_sess,
                session_id=session_id,
                commit_id=commit_id,
                logical_node_id=logical_node_id,
                branch_name=branch_name,
                actor=actor,
                action=action,
                decision=decision,
                rationale=rationale,
                source_link=source_link,
                before_hash=before_hash,
                after_hash=after_hash,
                metadata=metadata,
            )

    async def get_audit_log(
        self,
        session_id: str,
        *,
        logical_node_id: str | None = None,
        branch_name: str | None = None,
        actor: str | None = None,
        action: str | None = None,
        limit: int = 200,
    ) -> list[AuditEntry]:
        """Query the append-only audit log with optional filters."""
        async with self.db.session() as db_sess:
            stmt = select(AuditLogRecord).where(AuditLogRecord.session_id == session_id)
            if logical_node_id is not None:
                stmt = stmt.where(AuditLogRecord.logical_node_id == logical_node_id)
            if branch_name is not None:
                stmt = stmt.where(AuditLogRecord.branch_name == branch_name)
            if actor is not None:
                stmt = stmt.where(AuditLogRecord.actor == actor)
            if action is not None:
                stmt = stmt.where(AuditLogRecord.action == action)
            stmt = stmt.order_by(AuditLogRecord.seq_id.asc()).limit(limit)

            rows = (await db_sess.execute(stmt)).scalars().all()
            return [
                AuditEntry(
                    seq_id=r.seq_id,
                    event_id=r.event_id,
                    session_id=r.session_id,
                    commit_id=r.commit_id,
                    logical_node_id=r.logical_node_id,
                    branch_name=r.branch_name,
                    actor=r.actor,
                    action=r.action,
                    decision=AuditDecision(r.decision),
                    rationale=r.rationale,
                    source_link=r.source_link,
                    before_hash=r.before_hash,
                    after_hash=r.after_hash,
                    metadata=r.metadata_json,
                    timestamp=r.timestamp,
                )
                for r in rows
            ]

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _require_session(self, db_sess: AsyncSession, session_id: str) -> SessionRecord:
        rec = await db_sess.get(SessionRecord, session_id)
        if rec is None:
            raise NotFoundError(f"Session '{session_id}' not found")
        return rec

    async def _get_branch_record(
        self, db_sess: AsyncSession, session_id: str, branch_name: str
    ) -> BranchRecord | None:
        return (
            await db_sess.execute(
                select(BranchRecord).where(
                    BranchRecord.session_id == session_id,
                    BranchRecord.name == branch_name,
                )
            )
        ).scalar_one_or_none()

    async def _require_branch(
        self, db_sess: AsyncSession, session_id: str, branch_name: str
    ) -> BranchRecord:
        rec = await self._get_branch_record(db_sess, session_id, branch_name)
        if rec is None:
            raise NotFoundError(f"Branch '{branch_name}' not found in session '{session_id}'")
        return rec

    async def _resolve_target_commit(
        self,
        db_sess: AsyncSession,
        session_id: str,
        *,
        branch_name: str | None = None,
        commit_id: str | None = None,
    ) -> str | None:
        if commit_id is not None:
            cmt = await db_sess.get(CommitRecord, commit_id)
            if cmt is None or cmt.session_id != session_id:
                raise NotFoundError(f"Commit '{commit_id}' not found in session '{session_id}'")
            return cmt.id
        sess_rec = await self._require_session(db_sess, session_id)
        b_name = branch_name or sess_rec.active_branch
        branch_rec = await self._require_branch(db_sess, session_id, b_name)
        return branch_rec.head_commit_id

    async def _resolve_version_map_at_commit(
        self,
        db_sess: AsyncSession,
        session_id: str,
        commit_id: str | None,
    ) -> dict[str, str]:
        """Reconstruct {logical_node_id: version_id} along primary-parent DAG lineage."""
        if commit_id is None:
            return {}

        chain: list[str] = []
        cursor: str | None = commit_id
        seen: set[str] = set()
        while cursor is not None:
            if cursor in seen:
                raise ConflictError(f"Cycle in commit DAG at '{cursor}'")
            seen.add(cursor)
            chain.append(cursor)
            first_parent = (
                await db_sess.execute(
                    select(CommitParentRecord.parent_id)
                    .where(
                        CommitParentRecord.commit_id == cursor,
                        CommitParentRecord.ordinal == 0,
                    )
                )
            ).scalar_one_or_none()
            cursor = first_parent

        chain.reverse()  # oldest -> newest
        delta_rows = (
            await db_sess.execute(
                select(CommitDeltaRecord).where(CommitDeltaRecord.commit_id.in_(chain))
            )
        ).scalars().all()
        deltas_by_commit: dict[str, list[CommitDeltaRecord]] = {}
        for d in delta_rows:
            deltas_by_commit.setdefault(d.commit_id, []).append(d)

        state: dict[str, str] = {}
        for cid in chain:
            for d in deltas_by_commit.get(cid, []):
                if d.op == DeltaOp.DELETE.value or d.new_version_id is None:
                    state.pop(d.logical_node_id, None)
                else:
                    state[d.logical_node_id] = d.new_version_id
        return state

    async def _find_lca(
        self, db_sess: AsyncSession, commit_a: str, commit_b: str
    ) -> str | None:
        """Find lowest common ancestor across full multi-parent DAG."""

        async def _ancestors_with_depth(start: str) -> dict[str, int]:
            dist: dict[str, int] = {start: 0}
            queue: deque[str] = deque([start])
            while queue:
                cid = queue.popleft()
                d = dist[cid]
                parents = (
                    await db_sess.execute(
                        select(CommitParentRecord.parent_id).where(
                            CommitParentRecord.commit_id == cid
                        )
                    )
                ).scalars().all()
                for pid in parents:
                    if pid not in dist or d + 1 < dist[pid]:
                        dist[pid] = d + 1
                        queue.append(pid)
            return dist

        anc_a = await _ancestors_with_depth(commit_a)
        anc_b = await _ancestors_with_depth(commit_b)
        common = set(anc_a.keys()) & set(anc_b.keys())
        if not common:
            return None
        return min(common, key=lambda cid: (anc_a[cid] + anc_b[cid], max(anc_a[cid], anc_b[cid])))

    async def _get_or_create_node_key(
        self, db_sess: AsyncSession, session_id: str, logical_node_id: str
    ) -> NodeKeyRecord:
        existing = await db_sess.get(NodeKeyRecord, logical_node_id)
        if existing is not None:
            return existing
        rec = NodeKeyRecord(
            logical_node_id=logical_node_id,
            session_id=session_id,
            key_material=self.crypto.generate_key(),
            is_destroyed=False,
            created_at=_utcnow(),
        )
        db_sess.add(rec)
        return rec

    async def _create_encrypted_version(
        self,
        db_sess: AsyncSession,
        *,
        session_id: str,
        logical_node_id: str,
        commit_id: str,
        key_material: bytes,
        parent_node_id: str | None,
        content: str,
        summary: str | None,
        tier: MemoryTier,
        facets: dict[str, Any],
        confidence: int,
        source_link: str | None,
        trust_level: TrustLevel,
        retention_policy: RetentionPolicy,
        status: NodeStatus,
        extra_views: dict[str, Any],
        created_at: datetime,
    ) -> MemoryNodeVersionRecord:
        aad = logical_node_id.encode("utf-8")
        enc_content = self.crypto.encrypt(key_material, content, associated_data=aad)
        enc_facets = self.crypto.encrypt(
            key_material, _canonical_json(facets), associated_data=aad
        )
        enc_summary = (
            self.crypto.encrypt(key_material, summary, associated_data=aad)
            if summary is not None
            else None
        )

        rec = MemoryNodeVersionRecord(
            version_id=_new_id("ver"),
            logical_node_id=logical_node_id,
            session_id=session_id,
            parent_node_id=parent_node_id,
            tier=tier.value,
            trust_level=trust_level.value,
            status=status.value,
            confidence=confidence,
            source_link=source_link,
            retention_policy_json=retention_policy.model_dump(),
            encrypted_content=enc_content.ciphertext,
            content_nonce=enc_content.nonce,
            content_hash=enc_content.plaintext_hash,
            encrypted_facets=enc_facets.ciphertext,
            facets_nonce=enc_facets.nonce,
            facets_hash=enc_facets.plaintext_hash,
            encrypted_summary=enc_summary.ciphertext if enc_summary else None,
            summary_nonce=enc_summary.nonce if enc_summary else None,
            summary_hash=enc_summary.plaintext_hash if enc_summary else None,
            extra_views_json=extra_views,
            created_at=created_at,
            created_by_commit_id=commit_id,
        )
        db_sess.add(rec)
        return rec

    async def _create_tombstone_version(
        self,
        db_sess: AsyncSession,
        *,
        session_id: str,
        logical_node_id: str,
        commit_id: str,
        parent_node_id: str | None,
        tier: MemoryTier,
        trust_level: TrustLevel,
        source_link: str | None,
        created_at: datetime,
    ) -> MemoryNodeVersionRecord:
        rec = MemoryNodeVersionRecord(
            version_id=_new_id("ver"),
            logical_node_id=logical_node_id,
            session_id=session_id,
            parent_node_id=parent_node_id,
            tier=tier.value,
            trust_level=trust_level.value,
            status=NodeStatus.TOMBSTONED.value,
            confidence=0,
            source_link=source_link,
            retention_policy_json=RetentionPolicy().model_dump(),
            encrypted_content=b"",
            content_nonce=b"",
            content_hash=self.crypto.hash_text(TOMBSTONE_SENTINEL),
            encrypted_facets=b"",
            facets_nonce=b"",
            facets_hash=self.crypto.hash_text("{}"),
            encrypted_summary=None,
            summary_nonce=None,
            summary_hash=None,
            extra_views_json={},
            created_at=created_at,
            created_by_commit_id=commit_id,
        )
        db_sess.add(rec)
        return rec

    async def _decode_version(
        self, db_sess: AsyncSession, rec: MemoryNodeVersionRecord
    ) -> MemoryNode:
        key_rec = await db_sess.get(NodeKeyRecord, rec.logical_node_id)
        is_shredded = (
            rec.status == NodeStatus.TOMBSTONED.value
            or key_rec is None
            or key_rec.is_destroyed
            or key_rec.key_material is None
        )
        if is_shredded:
            return MemoryNode(
                id=rec.logical_node_id,
                version_id=rec.version_id,
                session_id=rec.session_id,
                parent_node_id=rec.parent_node_id,
                content=TOMBSTONE_SENTINEL,
                summary=None,
                tier=MemoryTier(rec.tier),
                facets={},
                confidence=0,
                source_link=rec.source_link,
                trust_level=TrustLevel(rec.trust_level),
                retention_policy=RetentionPolicy(**rec.retention_policy_json),
                status=NodeStatus.TOMBSTONED,
                content_hash=rec.content_hash,
                facets_hash=rec.facets_hash,
                summary_hash=rec.summary_hash,
                extra_views={},
                created_at=rec.created_at,
                created_by_commit_id=rec.created_by_commit_id,
            )

        assert key_rec is not None and key_rec.key_material is not None
        aad = rec.logical_node_id.encode("utf-8")
        content = self.crypto.decrypt(
            key_rec.key_material, rec.encrypted_content, rec.content_nonce, associated_data=aad
        )
        facets_raw = self.crypto.decrypt(
            key_rec.key_material, rec.encrypted_facets, rec.facets_nonce, associated_data=aad
        )
        summary: str | None = None
        if rec.encrypted_summary is not None and rec.summary_nonce is not None:
            summary = self.crypto.decrypt(
                key_rec.key_material, rec.encrypted_summary, rec.summary_nonce, associated_data=aad
            )

        return MemoryNode(
            id=rec.logical_node_id,
            version_id=rec.version_id,
            session_id=rec.session_id,
            parent_node_id=rec.parent_node_id,
            content=content,
            summary=summary,
            tier=MemoryTier(rec.tier),
            facets=json.loads(facets_raw),
            confidence=rec.confidence,
            source_link=rec.source_link,
            trust_level=TrustLevel(rec.trust_level),
            retention_policy=RetentionPolicy(**rec.retention_policy_json),
            status=NodeStatus(rec.status),
            content_hash=rec.content_hash,
            facets_hash=rec.facets_hash,
            summary_hash=rec.summary_hash,
            extra_views=rec.extra_views_json,
            created_at=rec.created_at,
            created_by_commit_id=rec.created_by_commit_id,
        )

    async def _hydrate_commit(self, db_sess: AsyncSession, rec: CommitRecord) -> Commit:
        parents = (
            await db_sess.execute(
                select(CommitParentRecord.parent_id)
                .where(CommitParentRecord.commit_id == rec.id)
                .order_by(CommitParentRecord.ordinal.asc())
            )
        ).scalars().all()
        deltas = (
            await db_sess.execute(
                select(CommitDeltaRecord).where(CommitDeltaRecord.commit_id == rec.id)
            )
        ).scalars().all()
        return Commit(
            id=rec.id,
            session_id=rec.session_id,
            parent_ids=list(parents),
            branch=rec.branch_name,
            topic_label=rec.topic_label,
            trigger_reason=rec.trigger_reason,
            node_deltas=[
                NodeDelta(
                    logical_node_id=d.logical_node_id,
                    op=DeltaOp(d.op),
                    prev_version_id=d.prev_version_id,
                    new_version_id=d.new_version_id,
                )
                for d in deltas
            ],
            author=rec.author,
            timestamp=rec.timestamp,
            is_rollback=rec.is_rollback,
            rollback_target_commit_id=rec.rollback_target_commit_id,
        )

    async def _append_audit(
        self,
        db_sess: AsyncSession,
        *,
        session_id: str,
        actor: str,
        action: str,
        decision: AuditDecision,
        rationale: str,
        commit_id: str | None = None,
        logical_node_id: str | None = None,
        branch_name: str | None = None,
        source_link: str | None = None,
        before_hash: str | None = None,
        after_hash: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        entry = AuditLogRecord(
            event_id=_new_id("aud"),
            session_id=session_id,
            commit_id=commit_id,
            logical_node_id=logical_node_id,
            branch_name=branch_name,
            actor=actor,
            action=action,
            decision=decision.value,
            rationale=rationale,
            source_link=source_link,
            before_hash=before_hash,
            after_hash=after_hash,
            metadata_json=metadata or {},
            timestamp=_utcnow(),
        )
        db_sess.add(entry)

    def _combine_hashes(self, rec: MemoryNodeVersionRecord) -> str:
        return self.crypto.hash_text(
            f"{rec.content_hash}:{rec.facets_hash}:{rec.summary_hash or ''}:{rec.status}"
        )

    def _to_session(self, rec: SessionRecord) -> Session:
        return Session(
            id=rec.id,
            name=rec.name,
            active_branch=rec.active_branch,
            metadata=rec.metadata_json,
            created_at=rec.created_at,
        )

    def _to_branch(self, rec: BranchRecord) -> Branch:
        return Branch(
            id=rec.id,
            session_id=rec.session_id,
            name=rec.name,
            head_commit_id=rec.head_commit_id,
            base_commit_id=rec.base_commit_id,
            created_by=rec.created_by,
            created_at=rec.created_at,
        )
