"""Domain enums for ContextForge."""

from __future__ import annotations

from enum import StrEnum


class MemoryTier(StrEnum):
    """Retention and compression tier for a memory node."""

    KEEP = "KEEP"
    SUMMARIZE = "SUMMARIZE"
    ARCHIVE = "ARCHIVE"


class TrustLevel(StrEnum):
    """Origin trust classification for memory poisoning defenses."""

    USER = "user"
    TOOL = "tool"
    EXTERNAL = "external"


class NodeStatus(StrEnum):
    """Lifecycle status of a memory node version."""

    ACTIVE = "active"
    PENDING = "pending"
    QUARANTINED = "quarantined"
    TOMBSTONED = "tombstoned"


class DeltaOp(StrEnum):
    """Operation recorded by a commit delta."""

    ADD = "ADD"
    UPDATE = "UPDATE"
    DELETE = "DELETE"
    TOMBSTONE = "TOMBSTONE"


class ConflictResolutionPolicy(StrEnum):
    """Policy governing merge conflict handling."""

    FAIL = "fail"
    KEEP_OURS = "keep_ours"
    KEEP_THEIRS = "keep_theirs"
    MANUAL = "manual"


class AuditDecision(StrEnum):
    """Standard audit log decision labels."""

    ACCEPTED = "ACCEPTED"
    CONFLICT_HELD = "CONFLICT_HELD"
    RESOLVED = "RESOLVED"
    ROLLED_BACK = "ROLLED_BACK"
    PURGED = "PURGED"
    BRANCHED = "BRANCHED"
    CREATED = "CREATED"
