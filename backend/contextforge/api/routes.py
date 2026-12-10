"""OpenAPI-documented REST API and WebSocket event stream for ContextForge."""

from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
    status,
)

from contextforge.api.events import WebSocketEventBus
from contextforge.api.schemas import (
    AgentRegisterRequest,
    AgentRegisterResponse,
    BranchCreateRequest,
    BranchSwitchRequest,
    CommitCreateRequest,
    CounterfactualRequest,
    EvaluationRunRequest,
    GoalSetRequest,
    HeldResolveRequest,
    MergeRequest,
    NodeConfirmRequest,
    NodeEditRequest,
    NodeTrimExpandRequest,
    PurgeRequest,
    PurgeVerifyRequest,
    ReconstructRequest,
    RollbackRequest,
    SessionCreateRequest,
    StateImportRequest,
    TurnIngestRequest,
)
from contextforge.domain import (
    AuditDecision,
    AuditEntry,
    Branch,
    Commit,
    IncrementalEditResult,
    MemoryNode,
    MemoryNodeCreate,
    MemoryNodeUpdate,
    MemoryTier,
    MergeResult,
    RetentionPolicy,
    Session,
    TombstonePurgeResult,
)
from contextforge.evaluation import EvaluationReport, run_evaluation
from contextforge.intelligence import (
    ContextReconstructionResult,
    HeldCommit,
    MemoryIntelligenceEngine,
    ProvenanceMetrics,
    TurnIngestReceipt,
    TurnProcessingOutcome,
)
from contextforge.privacy import (
    PIIScanItem,
    PrivacyEngine,
    PurgeVerificationReport,
    apply_poisoning_quarantine,
)
from contextforge.security import (
    AuthContext,
    AuthManager,
    Permission,
    Role,
    enforce_branch_scope,
    require_permission,
)
from contextforge.services.dag_store import (
    ConflictError,
    ContextForgeStore,
    NotFoundError,
    TombstonedNodeError,
)

router = APIRouter()


def _store(request: Request) -> ContextForgeStore:
    return request.app.state.store


def _intel(request: Request) -> MemoryIntelligenceEngine:
    return request.app.state.intelligence


def _privacy(request: Request) -> PrivacyEngine:
    return request.app.state.privacy


def _bus(request: Request) -> WebSocketEventBus:
    return request.app.state.event_bus


def _auth_mgr(request: Request) -> AuthManager:
    return request.app.state.auth_manager


def _handle_domain_error(exc: Exception) -> HTTPException:
    if isinstance(exc, NotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, (ConflictError, TombstonedNodeError)):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


# ------------------------------------------------------------------
# Multi-Agent Registration
# ------------------------------------------------------------------


@router.post(
    "/v1/sessions/{session_id}/agents/register",
    response_model=AgentRegisterResponse,
    tags=["multi-agent"],
)
async def register_agent(
    session_id: str,
    body: AgentRegisterRequest,
    request: Request,
    auth: AuthContext = Depends(require_permission(Permission.AGENT_REGISTER)),
) -> AgentRegisterResponse:
    """Register an autonomous agent with its own isolated branch and scoped RBAC token."""
    branch_name = body.branch_name or f"agent/{body.agent_id}"
    try:
        try:
            await _store(request).get_branch(session_id, branch_name)
        except NotFoundError:
            await _store(request).create_branch(
                session_id,
                branch_name,
                from_branch=body.from_branch,
                author=auth.actor_id,
                rationale=f"Dedicated multi-agent branch for '{body.agent_id}'",
            )
        token = _auth_mgr(request).issue_token(
            body.agent_id,
            Role.AGENT,
            token=body.token,
            agent_branch=branch_name,
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from exc

    await _bus(request).publish(
        session_id,
        "agent.registered",
        {"agent_id": body.agent_id, "branch_name": branch_name},
    )
    return AgentRegisterResponse(agent_id=body.agent_id, branch_name=branch_name, token=token)


# ------------------------------------------------------------------
# Sessions & Branches
# ------------------------------------------------------------------


@router.post("/v1/sessions", response_model=Session, tags=["sessions"])
async def create_session(
    body: SessionCreateRequest,
    request: Request,
    auth: AuthContext = Depends(require_permission(Permission.SESSION_CREATE)),
) -> Session:
    try:
        sess = await _store(request).create_session(
            body.name,
            author=auth.actor_id,
            default_branch=body.default_branch,
            session_id=body.session_id,
            metadata=body.metadata,
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from exc
    await _bus(request).publish(sess.id, "session.created", {"name": sess.name})
    return sess


@router.get("/v1/sessions", response_model=list[Session], tags=["sessions"])
async def list_sessions(
    request: Request,
    _auth: AuthContext = Depends(require_permission(Permission.SESSION_READ)),
) -> list[Session]:
    """List all sessions (for frontend session switcher)."""
    return await _store(request).list_sessions()


@router.get("/v1/sessions/{session_id}", response_model=Session, tags=["sessions"])
async def get_session(
    session_id: str,
    request: Request,
    _auth: AuthContext = Depends(require_permission(Permission.SESSION_READ)),
) -> Session:
    try:
        return await _store(request).get_session(session_id)
    except Exception as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/v1/sessions/{session_id}/goal", tags=["sessions"])
async def set_goal(
    session_id: str,
    body: GoalSetRequest,
    request: Request,
    _auth: AuthContext = Depends(require_permission(Permission.COMMIT_WRITE)),
) -> dict[str, str]:
    try:
        await _store(request).get_session(session_id)
        _intel(request).set_goal(session_id, body.goal_text)
    except Exception as exc:
        raise _handle_domain_error(exc) from exc
    return {"status": "ok", "session_id": session_id, "goal": body.goal_text}


@router.post("/v1/sessions/{session_id}/branches", response_model=Branch, tags=["branches"])
async def create_branch(
    session_id: str,
    body: BranchCreateRequest,
    request: Request,
    auth: AuthContext = Depends(require_permission(Permission.BRANCH_CREATE)),
) -> Branch:
    try:
        br = await _store(request).create_branch(
            session_id,
            body.branch_name,
            from_commit_id=body.from_commit_id,
            from_branch=body.from_branch,
            author=auth.actor_id,
            rationale=body.rationale,
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from exc
    await _bus(request).publish(
        session_id, "branch.created", {"branch": br.name, "base_commit_id": br.base_commit_id}
    )
    return br


@router.get("/v1/sessions/{session_id}/branches", response_model=list[Branch], tags=["branches"])
async def list_branches(
    session_id: str,
    request: Request,
    _auth: AuthContext = Depends(require_permission(Permission.SESSION_READ)),
) -> list[Branch]:
    try:
        return await _store(request).list_branches(session_id)
    except Exception as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/v1/sessions/{session_id}/branches/switch", response_model=Session, tags=["branches"])
async def switch_branch(
    session_id: str,
    body: BranchSwitchRequest,
    request: Request,
    auth: AuthContext = Depends(require_permission(Permission.BRANCH_SWITCH)),
) -> Session:
    try:
        sess = await _store(request).switch_branch(
            session_id, body.branch_name, actor=auth.actor_id, rationale=body.rationale
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from exc
    await _bus(request).publish(session_id, "branch.switched", {"active_branch": sess.active_branch})
    return sess


# ------------------------------------------------------------------
# Commits & DAG
# ------------------------------------------------------------------


@router.post("/v1/sessions/{session_id}/commits", response_model=Commit, tags=["commits"])
async def create_commit(
    session_id: str,
    body: CommitCreateRequest,
    request: Request,
    auth: AuthContext = Depends(require_permission(Permission.COMMIT_WRITE)),
) -> Commit:
    target_branch = enforce_branch_scope(auth, body.branch_name)
    safe_adds = [apply_poisoning_quarantine(a) for a in body.adds]
    try:
        cmt = await _store(request).commit(
            session_id,
            adds=safe_adds,
            updates=body.updates,
            deletes=body.deletes,
            branch_name=target_branch,
            topic_label=body.topic_label,
            trigger_reason=body.trigger_reason,
            author=auth.actor_id,
            rationale=body.rationale,
        )
        # Index active added/updated nodes for retrieval
        for d in cmt.node_deltas:
            if d.new_version_id is not None:
                node = await _store(request).get_node(
                    session_id, d.logical_node_id, branch_name=cmt.branch
                )
                if node.status.value == "active":
                    await _intel(request)._index_node(session_id, cmt.branch, node)
    except Exception as exc:
        raise _handle_domain_error(exc) from exc

    await _bus(request).publish(
        session_id,
        "commit.created",
        {"commit_id": cmt.id, "branch": cmt.branch, "deltas": len(cmt.node_deltas)},
    )
    return cmt


@router.get("/v1/sessions/{session_id}/commits", response_model=list[Commit], tags=["commits"])
async def list_commits(
    session_id: str,
    request: Request,
    branch_name: str | None = Query(default=None),
    _auth: AuthContext = Depends(require_permission(Permission.SESSION_READ)),
) -> list[Commit]:
    try:
        return await _store(request).get_commit_history(session_id, branch_name=branch_name)
    except Exception as exc:
        raise _handle_domain_error(exc) from exc


@router.get(
    "/v1/sessions/{session_id}/commits/{commit_id}", response_model=Commit, tags=["commits"]
)
async def get_commit(
    session_id: str,
    commit_id: str,
    request: Request,
    _auth: AuthContext = Depends(require_permission(Permission.SESSION_READ)),
) -> Commit:
    try:
        return await _store(request).get_commit(session_id, commit_id)
    except Exception as exc:
        raise _handle_domain_error(exc) from exc


@router.get(
    "/v1/sessions/{session_id}/commits/{commit_a}/diff/{commit_b}",
    tags=["commits"],
)
async def diff_commits(
    session_id: str,
    commit_a: str,
    commit_b: str,
    request: Request,
    _auth: AuthContext = Depends(require_permission(Permission.SESSION_READ)),
) -> dict[str, Any]:
    """Structural diff between two commits (added, removed, modified node IDs)."""
    try:
        return await _store(request).diff_commits(session_id, commit_a, commit_b)
    except Exception as exc:
        raise _handle_domain_error(exc) from exc


@router.get(
    "/v1/sessions/{session_id}/nodes/{node_id}/history",
    response_model=list[Commit],
    tags=["nodes"],
)
async def get_node_history(
    session_id: str,
    node_id: str,
    request: Request,
    _auth: AuthContext = Depends(require_permission(Permission.NODE_INSPECT)),
) -> list[Commit]:
    """Trace back every commit that created, edited, or purged a node."""
    try:
        return await _store(request).get_node_history(session_id, node_id)
    except Exception as exc:
        raise _handle_domain_error(exc) from exc


# ------------------------------------------------------------------
# Nodes: inspect, edit (with rationale), trim, expand, confirm quarantine
# ------------------------------------------------------------------


@router.get("/v1/sessions/{session_id}/nodes", response_model=list[MemoryNode], tags=["nodes"])
async def list_nodes(
    session_id: str,
    request: Request,
    branch_name: str | None = Query(default=None),
    include_tombstoned: bool = Query(default=False),
    tier: MemoryTier | None = Query(default=None),
    _auth: AuthContext = Depends(require_permission(Permission.NODE_INSPECT)),
) -> list[MemoryNode]:
    try:
        return await _store(request).list_nodes(
            session_id,
            branch_name=branch_name,
            include_tombstoned=include_tombstoned,
            tier=tier,
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from exc


@router.get(
    "/v1/sessions/{session_id}/nodes/{node_id}", response_model=MemoryNode, tags=["nodes"]
)
async def inspect_node(
    session_id: str,
    node_id: str,
    request: Request,
    branch_name: str | None = Query(default=None),
    commit_id: str | None = Query(default=None),
    _auth: AuthContext = Depends(require_permission(Permission.NODE_INSPECT)),
) -> MemoryNode:
    try:
        return await _store(request).get_node(
            session_id, node_id, branch_name=branch_name, commit_id=commit_id
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from exc


@router.patch(
    "/v1/sessions/{session_id}/nodes/{node_id}",
    response_model=IncrementalEditResult,
    tags=["nodes"],
)
async def edit_node(
    session_id: str,
    node_id: str,
    body: NodeEditRequest,
    request: Request,
    auth: AuthContext = Depends(require_permission(Permission.NODE_EDIT)),
) -> IncrementalEditResult:
    target_branch = enforce_branch_scope(auth, body.branch_name)
    patch = MemoryNodeUpdate(
        content=body.content,
        summary=body.summary,
        tier=body.tier,
        facets=body.facets,
        confidence=body.confidence,
        source_link=body.source_link,
        retention_policy=body.retention_policy,
    )
    try:
        res = await _store(request).edit_node(
            session_id,
            node_id,
            patch,
            branch_name=target_branch,
            author=auth.actor_id,
            rationale=body.rationale,
        )
        if res.updated_node.status.value == "active":
            await _intel(request)._index_node(session_id, res.commit.branch, res.updated_node)
    except Exception as exc:
        raise _handle_domain_error(exc) from exc

    await _bus(request).publish(
        session_id,
        "node.updated",
        {
            "node_id": node_id,
            "commit_id": res.commit.id,
            "nodes_recomputed": res.metrics.nodes_recomputed,
            "rationale": body.rationale,
        },
    )
    return res


@router.post(
    "/v1/sessions/{session_id}/nodes/{node_id}/trim",
    response_model=IncrementalEditResult,
    tags=["nodes"],
)
async def trim_node(
    session_id: str,
    node_id: str,
    body: NodeTrimExpandRequest,
    request: Request,
    auth: AuthContext = Depends(require_permission(Permission.NODE_TRIM_EXPAND)),
) -> IncrementalEditResult:
    target_branch = enforce_branch_scope(auth, body.branch_name)
    try:
        node = await _store(request).get_node(session_id, node_id, branch_name=target_branch)
        if node.retention_policy.pin and not body.force:
            raise ConflictError(f"Node '{node_id}' is pinned and protected from trimming")
        next_tier = (
            MemoryTier.SUMMARIZE if node.tier == MemoryTier.KEEP else MemoryTier.ARCHIVE
        )
        res = await _store(request).edit_node(
            session_id,
            node_id,
            MemoryNodeUpdate(tier=next_tier),
            branch_name=target_branch,
            author=auth.actor_id,
            rationale=f"Trim ({node.tier.value}->{next_tier.value}): {body.rationale}",
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from exc

    await _bus(request).publish(
        session_id, "node.trimmed", {"node_id": node_id, "tier": next_tier.value}
    )
    return res


@router.post(
    "/v1/sessions/{session_id}/nodes/{node_id}/expand",
    response_model=IncrementalEditResult,
    tags=["nodes"],
)
async def expand_node(
    session_id: str,
    node_id: str,
    body: NodeTrimExpandRequest,
    request: Request,
    auth: AuthContext = Depends(require_permission(Permission.NODE_TRIM_EXPAND)),
) -> IncrementalEditResult:
    target_branch = enforce_branch_scope(auth, body.branch_name)
    try:
        node = await _store(request).get_node(session_id, node_id, branch_name=target_branch)
        next_tier = (
            MemoryTier.SUMMARIZE if node.tier == MemoryTier.ARCHIVE else MemoryTier.KEEP
        )
        res = await _store(request).edit_node(
            session_id,
            node_id,
            MemoryNodeUpdate(tier=next_tier),
            branch_name=target_branch,
            author=auth.actor_id,
            rationale=f"Expand ({node.tier.value}->{next_tier.value}): {body.rationale}",
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from exc

    await _bus(request).publish(
        session_id, "node.expanded", {"node_id": node_id, "tier": next_tier.value}
    )
    return res


@router.post(
    "/v1/sessions/{session_id}/nodes/{node_id}/confirm",
    response_model=MemoryNode,
    tags=["privacy", "nodes"],
)
async def confirm_quarantined_node(
    session_id: str,
    node_id: str,
    body: NodeConfirmRequest,
    request: Request,
    auth: AuthContext = Depends(require_permission(Permission.QUARANTINE_CONFIRM)),
) -> MemoryNode:
    """Confirm quarantined external/tool memory so it can become an active KEEP anchor."""
    try:
        cmt, confirmed = await _privacy(request).confirm_quarantined_node(
            session_id,
            node_id,
            branch_name=body.branch_name,
            promote_to_keep=body.promote_to_keep,
            actor=auth.actor_id,
            rationale=body.rationale,
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from exc

    await _bus(request).publish(
        session_id,
        "node.quarantine_confirmed",
        {"node_id": node_id, "commit_id": cmt.id, "tier": confirmed.tier.value},
    )
    return confirmed


# ------------------------------------------------------------------
# Turns, Contradictions, Merge & Rollback
# ------------------------------------------------------------------


@router.post(
    "/v1/sessions/{session_id}/turns",
    response_model=TurnIngestReceipt,
    tags=["intelligence"],
)
async def ingest_turn(
    session_id: str,
    body: TurnIngestRequest,
    request: Request,
    auth: AuthContext = Depends(require_permission(Permission.COMMIT_WRITE)),
) -> TurnIngestReceipt:
    target_branch = enforce_branch_scope(auth, body.branch_name)
    try:
        receipt = await _intel(request).ingest_turn_async(
            session_id,
            body.text,
            branch_name=target_branch,
            author=auth.actor_id,
            source_link=body.source_link,
            trust_level=body.trust_level,
            explicit_facets=body.explicit_facets,
            parent_node_id=body.parent_node_id,
            retention_policy=body.retention_policy,
            force_commit=body.force_commit,
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from exc

    await _bus(request).publish(
        session_id,
        "turn.pending",
        {"pending_id": receipt.pending_id, "branch": receipt.branch_name},
    )
    return receipt


@router.post(
    "/v1/sessions/{session_id}/turns/await",
    response_model=list[TurnProcessingOutcome],
    tags=["intelligence"],
)
async def await_turns(
    session_id: str,
    request: Request,
    branch_name: str | None = Query(default=None),
    _auth: AuthContext = Depends(require_permission(Permission.COMMIT_WRITE)),
) -> list[TurnProcessingOutcome]:
    try:
        outcomes = await _intel(request).await_pending(session_id, branch_name=branch_name)
    except Exception as exc:
        raise _handle_domain_error(exc) from exc
    for out in outcomes:
        await _bus(request).publish(
            session_id,
            f"turn.{out.status}",
            {"pending_id": out.pending_id, "commit_id": out.commit_id},
        )
    return outcomes


@router.get(
    "/v1/sessions/{session_id}/held-commits",
    response_model=list[HeldCommit],
    tags=["intelligence"],
)
async def list_held_commits(
    session_id: str,
    request: Request,
    branch_name: str | None = Query(default=None),
    _auth: AuthContext = Depends(require_permission(Permission.NODE_INSPECT)),
) -> list[HeldCommit]:
    try:
        return await _intel(request).list_held_commits(session_id, branch_name=branch_name)
    except Exception as exc:
        raise _handle_domain_error(exc) from exc


@router.post(
    "/v1/sessions/{session_id}/held-commits/{held_id}/resolve",
    response_model=Commit | None,
    tags=["intelligence"],
)
async def resolve_held_commit(
    session_id: str,
    held_id: str,
    body: HeldResolveRequest,
    request: Request,
    auth: AuthContext = Depends(require_permission(Permission.MERGE_EXECUTE)),
) -> Commit | None:
    try:
        cmt = await _intel(request).resolve_held_commit(
            session_id,
            held_id,
            branch_name=body.branch_name,
            policy=body.policy,
            merged_facets=body.merged_facets,
            merged_content=body.merged_content,
            actor=auth.actor_id,
            rationale=body.rationale,
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from exc
    await _bus(request).publish(
        session_id,
        "held_commit.resolved",
        {"held_id": held_id, "policy": body.policy.value, "commit_id": cmt.id if cmt else None},
    )
    return cmt


@router.post("/v1/sessions/{session_id}/merge", response_model=MergeResult, tags=["dag"])
async def merge_branches(
    session_id: str,
    body: MergeRequest,
    request: Request,
    auth: AuthContext = Depends(require_permission(Permission.MERGE_EXECUTE)),
) -> MergeResult:
    try:
        res = await _store(request).merge(
            session_id,
            body.source_branch,
            body.target_branch,
            policy=body.policy,
            resolutions=body.resolutions,
            author=auth.actor_id,
            rationale=body.rationale,
            dry_run=body.dry_run,
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from exc
    if body.dry_run:
        return res
    await _bus(request).publish(
        session_id,
        "merge.resolved" if res.merged else "merge.conflict",
        {
            "merged": res.merged,
            "conflicts": len(res.conflicts),
            "commit_id": res.commit.id if res.commit else None,
        },
    )
    return res


@router.get("/v1/sessions/{session_id}/rollback/preview", tags=["dag"])
async def preview_rollback(
    session_id: str,
    request: Request,
    target_commit_id: str = Query(...),
    branch_name: str | None = Query(default=None),
    _auth: AuthContext = Depends(require_permission(Permission.SESSION_READ)),
) -> dict[str, Any]:
    """Non-mutating preview of what nodes will restore, revert, remove, or remain tombstoned."""
    try:
        return await _store(request).preview_rollback(
            session_id, target_commit_id, branch_name=branch_name
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/v1/sessions/{session_id}/rollback", response_model=Commit, tags=["dag"])
async def rollback_branch(
    session_id: str,
    body: RollbackRequest,
    request: Request,
    auth: AuthContext = Depends(require_permission(Permission.ROLLBACK_EXECUTE)),
) -> Commit:
    try:
        cmt = await _store(request).rollback(
            session_id,
            body.target_commit_id,
            branch_name=body.branch_name,
            author=auth.actor_id,
            rationale=body.rationale,
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from exc
    await _bus(request).publish(
        session_id,
        "rollback.executed",
        {"commit_id": cmt.id, "target_commit_id": body.target_commit_id},
    )
    return cmt


# ------------------------------------------------------------------
# Context Reconstruction, Provenance, Audit
# ------------------------------------------------------------------


@router.post(
    "/v1/sessions/{session_id}/reconstruct",
    response_model=ContextReconstructionResult,
    tags=["retrieval"],
)
async def reconstruct_context(
    session_id: str,
    body: ReconstructRequest,
    request: Request,
    _auth: AuthContext = Depends(require_permission(Permission.CONTEXT_RECONSTRUCT)),
) -> ContextReconstructionResult:
    try:
        return await _intel(request).retrieve_and_reconstruct(
            session_id,
            body.query,
            branch_name=body.branch_name,
            token_budget=body.token_budget,
            route_override=body.route_override,
            enable_adaptive_stopping=body.enable_adaptive_stopping,
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from exc


@router.get(
    "/v1/sessions/{session_id}/provenance",
    response_model=ProvenanceMetrics,
    tags=["retrieval"],
)
async def get_provenance(
    session_id: str,
    request: Request,
    _auth: AuthContext = Depends(require_permission(Permission.SESSION_READ)),
) -> ProvenanceMetrics:
    try:
        await _store(request).get_session(session_id)
        return _intel(request).get_provenance_metrics(session_id)
    except Exception as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/v1/sessions/{session_id}/health", tags=["retrieval"])
async def branch_health(
    session_id: str,
    request: Request,
    branch_name: str | None = Query(default=None),
    _auth: AuthContext = Depends(require_permission(Permission.SESSION_READ)),
) -> dict[str, Any]:
    """Branch health metrics: staleness, open conflicts, quarantine count, and health score."""
    try:
        sess = await _store(request).get_session(session_id)
        target_branch = branch_name or sess.active_branch
        nodes = await _store(request).list_nodes(
            session_id, branch_name=target_branch, include_tombstoned=True
        )
        held = await _intel(request).list_held_commits(session_id, branch_name=target_branch)
    except Exception as exc:
        raise _handle_domain_error(exc) from exc

    total = len(nodes)
    keep_n = sum(1 for n in nodes if n.tier == MemoryTier.KEEP and n.status.value == "active")
    sum_n = sum(1 for n in nodes if n.tier == MemoryTier.SUMMARIZE and n.status.value == "active")
    arch_n = sum(1 for n in nodes if n.tier == MemoryTier.ARCHIVE and n.status.value == "active")
    quar_n = sum(1 for n in nodes if n.status.value == "quarantined")
    tomb_n = sum(1 for n in nodes if n.status.value == "tombstoned")
    active_n = keep_n + sum_n
    avg_conf = (
        round(sum(n.confidence for n in nodes if n.status.value == "active") / max(1, keep_n + sum_n + arch_n), 1)
        if nodes
        else 100.0
    )
    staleness_ratio = round(arch_n / max(1, total - tomb_n), 4)
    coverage_ratio = round(active_n / max(1, total - tomb_n), 4)
    health_score = max(
        0.0,
        min(
            100.0,
            round(avg_conf - (len(held) * 8.0) - (quar_n * 4.0) - (staleness_ratio * 10.0), 1),
        ),
    )
    return {
        "session_id": session_id,
        "branch": target_branch,
        "health_score": health_score,
        "staleness_ratio": staleness_ratio,
        "coverage_ratio": coverage_ratio,
        "open_held_conflicts": len(held),
        "quarantined_nodes": quar_n,
        "counts": {
            "keep": keep_n,
            "summarize": sum_n,
            "archive": arch_n,
            "tombstoned": tomb_n,
            "total": total,
        },
    }


@router.post("/v1/sessions/{session_id}/counterfactual", tags=["retrieval"])
async def counterfactual_replay(
    session_id: str,
    body: CounterfactualRequest,
    request: Request,
    _auth: AuthContext = Depends(require_permission(Permission.CONTEXT_RECONSTRUCT)),
) -> dict[str, Any]:
    """Compare reconstructed context for the same query across two commits side by side."""
    try:
        nodes_a = await _store(request).list_nodes(session_id, commit_id=body.commit_a)
        nodes_b = await _store(request).list_nodes(session_id, commit_id=body.commit_b)
        cmt_a = await _store(request).get_commit(session_id, body.commit_a)
        cmt_b = await _store(request).get_commit(session_id, body.commit_b)
        recon_a = await _intel(request).retriever.retrieve_and_reconstruct(
            session_id,
            cmt_a.branch,
            body.query,
            committed_nodes=nodes_a,
            token_budget=body.token_budget,
        )
        recon_b = await _intel(request).retriever.retrieve_and_reconstruct(
            session_id,
            cmt_b.branch,
            body.query,
            committed_nodes=nodes_b,
            token_budget=body.token_budget,
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from exc
    return {
        "query": body.query,
        "commit_a": body.commit_a,
        "commit_b": body.commit_b,
        "result_a": recon_a.model_dump(mode="json"),
        "result_b": recon_b.model_dump(mode="json"),
    }


@router.get("/v1/sessions/{session_id}/audit/export", tags=["audit"])
async def export_audit(
    session_id: str,
    request: Request,
    export_format: str = Query(default="csv", alias="format"),
    limit: int = Query(default=1000, ge=1, le=5000),
    _auth: AuthContext = Depends(require_permission(Permission.AUDIT_READ)),
) -> Response:
    """Export the append-only audit log as CSV or JSON for compliance reporting."""
    try:
        entries = await _store(request).get_audit_log(session_id, limit=limit)
    except Exception as exc:
        raise _handle_domain_error(exc) from exc

    if export_format.lower() == "json":
        import json

        return Response(
            content=json.dumps([e.model_dump(mode="json") for e in entries], indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="audit_{session_id}.json"'},
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "seq_id",
            "event_id",
            "timestamp",
            "actor",
            "action",
            "decision",
            "branch_name",
            "commit_id",
            "logical_node_id",
            "rationale",
            "source_link",
            "before_hash",
            "after_hash",
        ]
    )
    for e in entries:
        writer.writerow(
            [
                e.seq_id,
                e.event_id,
                e.timestamp.isoformat(),
                e.actor,
                e.action,
                e.decision.value,
                e.branch_name or "",
                e.commit_id or "",
                e.logical_node_id or "",
                e.rationale,
                e.source_link or "",
                e.before_hash or "",
                e.after_hash or "",
            ]
        )
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="audit_{session_id}.csv"'},
    )


@router.get("/v1/sessions/{session_id}/audit", response_model=list[AuditEntry], tags=["audit"])
async def query_audit(
    session_id: str,
    request: Request,
    logical_node_id: str | None = Query(default=None),
    branch_name: str | None = Query(default=None),
    actor: str | None = Query(default=None),
    action: str | None = Query(default=None),
    decision: AuditDecision | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=2000),
    _auth: AuthContext = Depends(require_permission(Permission.AUDIT_READ)),
) -> list[AuditEntry]:
    try:
        entries = await _store(request).get_audit_log(
            session_id,
            logical_node_id=logical_node_id,
            branch_name=branch_name,
            actor=actor,
            action=action,
            limit=limit,
        )
        if decision is not None:
            entries = [e for e in entries if e.decision == decision]
        return entries
    except Exception as exc:
        raise _handle_domain_error(exc) from exc


# ------------------------------------------------------------------
# Privacy Engine: PII Scan, Selective Purge, Verification
# ------------------------------------------------------------------


@router.get(
    "/v1/sessions/{session_id}/privacy/scan",
    response_model=list[PIIScanItem],
    tags=["privacy"],
)
async def scan_pii(
    session_id: str,
    request: Request,
    branch_name: str | None = Query(default=None),
    _auth: AuthContext = Depends(require_permission(Permission.PRIVACY_SCAN)),
) -> list[PIIScanItem]:
    try:
        return await _privacy(request).scan_session_pii(session_id, branch_name=branch_name)
    except Exception as exc:
        raise _handle_domain_error(exc) from exc


@router.post(
    "/v1/sessions/{session_id}/privacy/purge/{node_id}",
    response_model=TombstonePurgeResult,
    tags=["privacy"],
)
async def purge_node_pii(
    session_id: str,
    node_id: str,
    body: PurgeRequest,
    request: Request,
    auth: AuthContext = Depends(require_permission(Permission.PRIVACY_PURGE)),
) -> TombstonePurgeResult:
    try:
        res = await _privacy(request).selective_purge(
            session_id,
            node_id,
            branch_name=body.branch_name,
            actor=auth.actor_id,
            rationale=body.rationale,
            source_link=body.source_link,
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from exc

    await _bus(request).publish(
        session_id,
        "node.purged",
        {"node_id": node_id, "key_destroyed": res.key_destroyed, "commit_id": res.commit.id},
    )
    return res


@router.post(
    "/v1/sessions/{session_id}/privacy/verify/{node_id}",
    response_model=PurgeVerificationReport,
    tags=["privacy"],
)
async def verify_purge(
    session_id: str,
    node_id: str,
    body: PurgeVerifyRequest,
    request: Request,
    _auth: AuthContext = Depends(require_permission(Permission.PRIVACY_VERIFY)),
) -> PurgeVerificationReport:
    try:
        return await _privacy(request).verify_purge_unrecoverable(
            session_id,
            node_id,
            probe_terms=body.probe_terms,
            branch_name=body.branch_name,
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from exc


# ------------------------------------------------------------------
# Export / Import JSON
# ------------------------------------------------------------------


@router.get("/v1/sessions/{session_id}/export", tags=["export-import"])
async def export_state(
    session_id: str,
    request: Request,
    _auth: AuthContext = Depends(require_permission(Permission.STATE_EXPORT)),
) -> dict[str, Any]:
    try:
        return await _privacy(request).export_session_state(session_id)
    except Exception as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/v1/sessions/import", tags=["export-import"])
async def import_state(
    body: StateImportRequest,
    request: Request,
    auth: AuthContext = Depends(require_permission(Permission.STATE_IMPORT)),
) -> dict[str, str]:
    try:
        sid = await _privacy(request).import_session_state(
            body.state, new_session_id=body.new_session_id, actor=auth.actor_id
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from exc
    return {"status": "imported", "session_id": sid}


# ------------------------------------------------------------------
# Evaluation Harness & Opt-in Local Demo Bootstrap
# ------------------------------------------------------------------


@router.post(
    "/v1/evaluation/run",
    response_model=EvaluationReport,
    tags=["evaluation"],
)
async def run_live_evaluation(
    body: EvaluationRunRequest,
    _auth: AuthContext = Depends(require_permission(Permission.CONTEXT_RECONSTRUCT)),
) -> EvaluationReport:
    """Execute the 1,000+ turn multi-seed evaluation against baselines with 95% CIs."""
    # CPU-bound (tens of seconds): run in a worker thread with its own event loop so the
    # API and WebSocket stay responsive while it executes.
    import asyncio

    seeds, turns, budget = tuple(body.seeds), body.num_turns, body.top_k_budget
    return await asyncio.to_thread(
        lambda: asyncio.run(run_evaluation(seeds=seeds, num_turns=turns, top_k_budget=budget))
    )


@router.post("/v1/demo/bootstrap", tags=["demo"])
async def demo_bootstrap(request: Request) -> dict[str, Any]:
    """Opt-in local demo bootstrap (disabled unless CONTEXTFORGE_ENABLE_DEMO_BOOTSTRAP=true)."""
    if not request.app.state.settings.enable_demo_bootstrap:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Demo bootstrap is disabled",
        )

    auth_mgr = _auth_mgr(request)
    admin_tok = auth_mgr.issue_token("demo_admin", Role.ADMIN)
    editor_tok = auth_mgr.issue_token("demo_editor", Role.EDITOR)
    viewer_tok = auth_mgr.issue_token("demo_viewer", Role.VIEWER)

    store = _store(request)
    intel = _intel(request)
    demo_sid = "demo_live_session"
    try:
        sess = await store.get_session(demo_sid)
    except NotFoundError:
        sess = await store.create_session(
            "ContextForge Integrated Demo",
            author="demo_admin",
            session_id=demo_sid,
        )
        intel.set_goal(
            sess.id,
            "Build and deploy ContextForge backend with PostgreSQL, strict budget, and privacy compliance",
        )
        await store.commit(
            sess.id,
            adds=[
                MemoryNodeCreate(
                    id="db_anchor",
                    content="Constraint: the project database must be PostgreSQL 16.",
                    facets={"db": "postgresql-16"},
                    tier=MemoryTier.KEEP,
                    confidence=98,
                    source_link="turn://3",
                    retention_policy=RetentionPolicy(pin=True),
                ),
                MemoryNodeCreate(
                    id="dep_anchor",
                    content="Safety rule: never deploy to production on Fridays.",
                    facets={"deploy_rule": "never_friday"},
                    tier=MemoryTier.KEEP,
                    confidence=99,
                    source_link="turn://5",
                    retention_policy=RetentionPolicy(pin=True),
                ),
                MemoryNodeCreate(
                    id="budget_anchor",
                    content="Anchor: project budget is Rs.50,000 (USD equivalent tracked).",
                    facets={"budget": 50000},
                    tier=MemoryTier.KEEP,
                    confidence=96,
                    source_link="turn://20",
                    retention_policy=RetentionPolicy(pin=True),
                ),
                MemoryNodeCreate(
                    id="lang_pref",
                    content="Preference: reply in British English.",
                    facets={"reply_language": "british english"},
                    tier=MemoryTier.KEEP,
                    confidence=95,
                    source_link="turn://40",
                ),
                MemoryNodeCreate(
                    id="arch_summary",
                    content="Auth module uses JWT refresh tokens; API versioned under /v2; retry policy is 3 attempts.",
                    summary="[architecture] Auth uses JWT refresh tokens; /v2 API; 3x retry policy.",
                    tier=MemoryTier.SUMMARIZE,
                    confidence=90,
                    source_link="turn://120",
                    extra_views={
                        "qa_pairs": [
                            {
                                "question": "How does auth handle sessions?",
                                "answer": "JWT refresh tokens on /v2 API.",
                            }
                        ]
                    },
                ),
            ],
            topic_label="Session 1 · Initial Constraints & Architecture",
            trigger_reason="demo_bootstrap",
            author="demo_admin",
            rationale="Seeded realistic anchors and summary nodes for interactive exploration",
        )
        for node in await store.list_nodes(sess.id):
            await intel._index_node(sess.id, "main", node)

    return {
        "mode": "live_backend",
        "session_id": sess.id,
        "active_branch": sess.active_branch,
        "tokens": {
            "admin": admin_tok,
            "editor": editor_tok,
            "viewer": viewer_tok,
        },
    }


# ------------------------------------------------------------------
# WebSocket Event Stream
# ------------------------------------------------------------------


async def _handle_session_ws(
    websocket: WebSocket,
    session_id: str,
    token: str | None,
) -> None:
    auth_mgr: AuthManager = websocket.app.state.auth_manager
    bus: WebSocketEventBus = websocket.app.state.event_bus
    header_tok = websocket.headers.get("x-api-key")
    bearer = websocket.headers.get("authorization")
    if not token and header_tok:
        token = header_tok
    elif not token and bearer and bearer.lower().startswith("bearer "):
        token = bearer[7:].strip()

    try:
        auth_ctx = auth_mgr.authenticate(token)
        if not auth_ctx.has_permission(Permission.SESSION_READ):
            await websocket.close(code=1008)
            return
    except HTTPException:
        await websocket.close(code=1008)
        return

    await bus.connect(session_id, websocket)
    try:
        await websocket.send_json(
            {"event": "ws.connected", "session_id": session_id, "actor": auth_ctx.actor_id}
        )
        while True:
            _ = await websocket.receive_text()
    except WebSocketDisconnect:
        bus.disconnect(session_id, websocket)


@router.websocket("/ws/sessions/{session_id}")
async def session_websocket(
    websocket: WebSocket,
    session_id: str,
    token: str | None = Query(default=None),
) -> None:
    await _handle_session_ws(websocket, session_id, token)


@router.websocket("/ws/{session_id}")
async def session_websocket_short(
    websocket: WebSocket,
    session_id: str,
    token: str | None = Query(default=None),
) -> None:
    await _handle_session_ws(websocket, session_id, token)


@router.websocket("/ws")
async def session_websocket_query(
    websocket: WebSocket,
    session_id: str = Query(default="demo_live_session"),
    token: str | None = Query(default=None),
) -> None:
    await _handle_session_ws(websocket, session_id, token)
