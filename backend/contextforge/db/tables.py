"""SQLAlchemy ORM tables for ContextForge (SQLite & Postgres compatible)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from contextforge.db.base import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class SessionRecord(Base):
    """Session container holding an isolated branch/commit DAG."""

    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    active_branch: Mapped[str] = mapped_column(String(128), nullable=False, default="main")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class BranchRecord(Base):
    """Named branch pointer into the commit DAG."""

    __tablename__ = "branches"
    __table_args__ = (
        UniqueConstraint("session_id", "name", name="uq_branches_session_name"),
        Index("ix_branches_session", "session_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    head_commit_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    base_commit_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class CommitRecord(Base):
    """Immutable commit metadata in the ContextForge DAG."""

    __tablename__ = "commits"
    __table_args__ = (Index("ix_commits_session_branch", "session_id", "branch_name"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    branch_name: Mapped[str] = mapped_column(String(128), nullable=False)
    topic_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    trigger_reason: Mapped[str] = mapped_column(String(255), nullable=False)
    author: Mapped[str] = mapped_column(String(128), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    is_rollback: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    rollback_target_commit_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class CommitParentRecord(Base):
    """Ordered parent links for DAG commits (supports 0, 1, or 2+ parents for merges)."""

    __tablename__ = "commit_parents"
    __table_args__ = (Index("ix_commit_parents_parent", "parent_id"),)

    commit_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("commits.id", ondelete="CASCADE"), primary_key=True
    )
    parent_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("commits.id", ondelete="CASCADE"), primary_key=True
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class NodeKeyRecord(Base):
    """Per-logical-node AES-256-GCM encryption key for crypto-shredding."""

    __tablename__ = "node_keys"
    __table_args__ = (Index("ix_node_keys_session", "session_id"),)

    logical_node_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    key_material: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    is_destroyed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    destroyed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MemoryNodeVersionRecord(Base):
    """Immutable content-versioned memory node (shared structurally across commits)."""

    __tablename__ = "memory_node_versions"
    __table_args__ = (
        Index("ix_node_versions_logical", "session_id", "logical_node_id"),
        Index("ix_node_versions_parent", "session_id", "parent_node_id"),
    )

    version_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    logical_node_id: Mapped[str] = mapped_column(String(64), nullable=False)
    session_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    parent_node_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tier: Mapped[str] = mapped_column(String(32), nullable=False)
    trust_level: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    confidence: Mapped[int] = mapped_column(Integer, nullable=False)
    source_link: Mapped[str | None] = mapped_column(Text, nullable=True)
    retention_policy_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    encrypted_content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    content_nonce: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    encrypted_facets: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    facets_nonce: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    facets_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    encrypted_summary: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    summary_nonce: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    summary_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Reserved extensible slot for Part B multi-view data (QA pairs, valuation metadata)
    extra_views_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    created_by_commit_id: Mapped[str] = mapped_column(String(64), nullable=False)


class CommitDeltaRecord(Base):
    """Delta entry linking a commit to only the logical nodes changed in that commit."""

    __tablename__ = "commit_deltas"
    __table_args__ = (
        UniqueConstraint("commit_id", "logical_node_id", name="uq_commit_delta_node"),
        Index("ix_commit_deltas_commit", "commit_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    commit_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("commits.id", ondelete="CASCADE"), nullable=False
    )
    logical_node_id: Mapped[str] = mapped_column(String(64), nullable=False)
    op: Mapped[str] = mapped_column(String(32), nullable=False)
    prev_version_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("memory_node_versions.version_id"), nullable=True
    )
    new_version_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("memory_node_versions.version_id"), nullable=True
    )


class AuditLogRecord(Base):
    """Append-only audit trail recording every mutation with before/after hashes."""

    __tablename__ = "audit_log"
    __table_args__ = (
        Index("ix_audit_session_seq", "session_id", "seq_id"),
        Index("ix_audit_node", "session_id", "logical_node_id"),
    )

    seq_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    session_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    commit_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    logical_node_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    branch_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    actor: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    decision: Mapped[str] = mapped_column(String(64), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    source_link: Mapped[str | None] = mapped_column(Text, nullable=True)
    before_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    after_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
