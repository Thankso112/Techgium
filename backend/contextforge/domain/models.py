"""Pydantic v2 domain models for ContextForge."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from contextforge.domain.enums import (
    AuditDecision,
    DeltaOp,
    MemoryTier,
    NodeStatus,
    TrustLevel,
)

TOMBSTONE_SENTINEL = "[TOMBSTONED]"


class RetentionPolicy(BaseModel):
    """Retention controls governing pin, session decay, and soft forgetting."""

    model_config = ConfigDict(frozen=True)

    pin: bool = False
    decay_after_n_sessions: int | None = Field(default=None, ge=0)
    soft_forget: bool = False


class MemoryNodeCreate(BaseModel):
    """Input payload to create a new memory node inside a commit."""

    id: str | None = Field(default=None, description="Optional caller-supplied logical node ID.")
    parent_node_id: str | None = Field(
        default=None,
        description="Optional parent node ID in the memory summary hierarchy.",
    )
    content: str
    summary: str | None = None
    tier: MemoryTier = MemoryTier.KEEP
    facets: dict[str, Any] = Field(default_factory=dict)
    confidence: int = Field(default=100, ge=0, le=100)
    source_link: str | None = None
    trust_level: TrustLevel = TrustLevel.USER
    retention_policy: RetentionPolicy = Field(default_factory=RetentionPolicy)
    status: NodeStatus = NodeStatus.ACTIVE
    extra_views: dict[str, Any] = Field(default_factory=dict)

    @field_validator("confidence")
    @classmethod
    def _validate_confidence(cls, value: int) -> int:
        if not 0 <= value <= 100:
            raise ValueError("confidence must be between 0 and 100")
        return value


class MemoryNodeUpdate(BaseModel):
    """Partial update payload for an existing memory node."""

    content: str | None = None
    summary: str | None = None
    tier: MemoryTier | None = None
    facets: dict[str, Any] | None = None
    confidence: int | None = Field(default=None, ge=0, le=100)
    source_link: str | None = None
    trust_level: TrustLevel | None = None
    retention_policy: RetentionPolicy | None = None
    status: NodeStatus | None = None
    parent_node_id: str | None = None
    extra_views: dict[str, Any] | None = None


class MemoryNode(BaseModel):
    """Resolved memory node at a commit or branch state."""

    id: str
    version_id: str
    session_id: str
    parent_node_id: str | None = None
    content: str
    summary: str | None = None
    tier: MemoryTier
    facets: dict[str, Any] = Field(default_factory=dict)
    confidence: int = Field(ge=0, le=100)
    source_link: str | None = None
    trust_level: TrustLevel
    retention_policy: RetentionPolicy = Field(default_factory=RetentionPolicy)
    status: NodeStatus = NodeStatus.ACTIVE
    content_hash: str
    facets_hash: str
    summary_hash: str | None = None
    extra_views: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    created_by_commit_id: str

    @property
    def is_tombstoned(self) -> bool:
        return self.status == NodeStatus.TOMBSTONED


class NodeDelta(BaseModel):
    """Single node change stored in a delta commit."""

    logical_node_id: str
    op: DeltaOp
    prev_version_id: str | None = None
    new_version_id: str | None = None


class Commit(BaseModel):
    """Immutable commit node in the ContextForge commit DAG."""

    id: str
    session_id: str
    parent_ids: list[str] = Field(default_factory=list)
    branch: str
    topic_label: str | None = None
    trigger_reason: str
    node_deltas: list[NodeDelta] = Field(default_factory=list)
    author: str
    timestamp: datetime
    is_rollback: bool = False
    rollback_target_commit_id: str | None = None


class Branch(BaseModel):
    """Named branch pointer into the commit DAG."""

    id: str
    session_id: str
    name: str
    head_commit_id: str | None = None
    base_commit_id: str | None = None
    created_by: str
    created_at: datetime


class Session(BaseModel):
    """Top-level session container isolating commit DAGs."""

    id: str
    name: str
    active_branch: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class MergeConflict(BaseModel):
    """Facet or structural conflict detected during a three-way DAG merge."""

    logical_node_id: str
    conflict_type: str  # "facet_conflict" | "content_conflict" | "delete_modify_conflict"
    facet_key: str | None = None
    base_value: Any = None
    ours_value: Any = None
    theirs_value: Any = None
    reason: str


class ManualConflictResolution(BaseModel):
    """User-supplied resolution for a specific conflict."""

    logical_node_id: str
    facet_key: str | None = None
    resolved_value: Any = None
    resolved_content: str | None = None
    use_side: str | None = Field(
        default=None,
        description="Optional shortcut: 'ours' or 'theirs' when not supplying resolved_value.",
    )


class MergeResult(BaseModel):
    """Outcome of a branch merge attempt."""

    merged: bool
    source_branch: str
    target_branch: str
    base_commit_id: str | None = None
    commit: Commit | None = None
    conflicts: list[MergeConflict] = Field(default_factory=list)


class UpdateCostMetrics(BaseModel):
    """Measured cost and depth of a localized incremental hierarchy update."""

    edited_node_id: str
    nodes_recomputed: int
    total_nodes_in_branch: int
    hierarchy_depth: int
    recomputed_node_ids: list[str]
    elapsed_ms: float


class IncrementalEditResult(BaseModel):
    """Result of an incremental node edit including commit and cost metrics."""

    commit: Commit
    updated_node: MemoryNode
    metrics: UpdateCostMetrics


class AuditEntry(BaseModel):
    """Immutable append-only audit log entry."""

    seq_id: int
    event_id: str
    session_id: str
    commit_id: str | None = None
    logical_node_id: str | None = None
    branch_name: str | None = None
    actor: str
    action: str
    decision: AuditDecision
    rationale: str
    source_link: str | None = None
    before_hash: str | None = None
    after_hash: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime


class TombstonePurgeResult(BaseModel):
    """Outcome of a crypto-shredding tombstone purge."""

    logical_node_id: str
    commit: Commit
    key_destroyed: bool
    recomputed_ancestors: list[str] = Field(default_factory=list)
