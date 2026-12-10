"""OpenAPI-documented Pydantic v2 request/response schemas for the REST API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from contextforge.domain import (
    ConflictResolutionPolicy,
    ManualConflictResolution,
    MemoryNodeCreate,
    MemoryNodeUpdate,
    MemoryTier,
    RetentionPolicy,
    TrustLevel,
)
from contextforge.intelligence import HeldCommitResolutionPolicy, QueryRoute


class SessionCreateRequest(BaseModel):
    name: str
    session_id: str | None = None
    default_branch: str = "main"
    metadata: dict[str, Any] = Field(default_factory=dict)


class GoalSetRequest(BaseModel):
    goal_text: str


class BranchCreateRequest(BaseModel):
    branch_name: str
    from_commit_id: str | None = None
    from_branch: str | None = None
    rationale: str = "Branch created via API"


class BranchSwitchRequest(BaseModel):
    branch_name: str
    rationale: str = "Branch switched via API"


class AgentRegisterRequest(BaseModel):
    agent_id: str
    branch_name: str | None = None
    from_branch: str = "main"
    token: str | None = None


class AgentRegisterResponse(BaseModel):
    agent_id: str
    branch_name: str
    token: str


class CommitCreateRequest(BaseModel):
    branch_name: str | None = None
    adds: list[MemoryNodeCreate] = Field(default_factory=list)
    updates: dict[str, MemoryNodeUpdate] = Field(default_factory=dict)
    deletes: list[str] = Field(default_factory=list)
    topic_label: str | None = None
    trigger_reason: str = "api_commit"
    rationale: str | None = None


class NodeEditRequest(BaseModel):
    branch_name: str | None = None
    content: str | None = None
    summary: str | None = None
    tier: MemoryTier | None = None
    facets: dict[str, Any] | None = None
    confidence: int | None = Field(default=None, ge=0, le=100)
    source_link: str | None = None
    retention_policy: RetentionPolicy | None = None
    rationale: str = Field(..., min_length=3, description="Mandatory audit rationale for node edit")


class NodeTrimExpandRequest(BaseModel):
    branch_name: str | None = None
    rationale: str = Field(..., min_length=3)
    force: bool = False


class NodeConfirmRequest(BaseModel):
    branch_name: str | None = None
    promote_to_keep: bool = True
    rationale: str = "User confirmed quarantined external/tool content"


class TurnIngestRequest(BaseModel):
    text: str
    branch_name: str | None = None
    source_link: str | None = None
    trust_level: TrustLevel = TrustLevel.USER
    explicit_facets: dict[str, Any] = Field(default_factory=dict)
    parent_node_id: str | None = None
    retention_policy: RetentionPolicy | None = None
    force_commit: bool = False


class HeldResolveRequest(BaseModel):
    branch_name: str | None = None
    policy: HeldCommitResolutionPolicy = HeldCommitResolutionPolicy.KEEP_EXISTING
    merged_facets: dict[str, Any] | None = None
    merged_content: str | None = None
    rationale: str = "Resolved via API"


class MergeRequest(BaseModel):
    source_branch: str
    target_branch: str
    policy: ConflictResolutionPolicy = ConflictResolutionPolicy.FAIL
    resolutions: list[ManualConflictResolution] = Field(default_factory=list)
    rationale: str | None = None
    dry_run: bool = Field(
        default=False,
        description="Detect conflicts only: nothing is committed or written to the audit log.",
    )


class RollbackRequest(BaseModel):
    target_commit_id: str
    branch_name: str | None = None
    rationale: str = "State-preserving rollback via API"


class ReconstructRequest(BaseModel):
    query: str
    branch_name: str | None = None
    token_budget: int = Field(default=800, gt=0)
    route_override: QueryRoute | None = None
    enable_adaptive_stopping: bool = True


class PurgeRequest(BaseModel):
    branch_name: str | None = None
    rationale: str = "Selective PII purge via API"
    source_link: str | None = None


class PurgeVerifyRequest(BaseModel):
    branch_name: str | None = None
    probe_terms: list[str] = Field(default_factory=list)


class StateImportRequest(BaseModel):
    state: dict[str, Any]
    new_session_id: str | None = None


class EvaluationRunRequest(BaseModel):
    seeds: list[int] = Field(default_factory=lambda: [11, 22])
    num_turns: int = Field(default=1000, ge=1000, le=5000)
    top_k_budget: int = Field(default=350, gt=0)


class CounterfactualRequest(BaseModel):
    query: str
    commit_a: str
    commit_b: str
    token_budget: int = Field(default=600, gt=0)


