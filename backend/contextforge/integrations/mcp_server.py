"""MCP (Model Context Protocol) server exposing ContextForge memory tools."""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer

from contextforge.domain import MemoryNodeCreate, MemoryNodeUpdate, MemoryTier, TrustLevel
from contextforge.intelligence import MemoryIntelligenceEngine, QueryRoute
from contextforge.privacy import PrivacyEngine, apply_poisoning_quarantine
from contextforge.services.dag_store import ContextForgeStore


def create_mcp_server(
    store: ContextForgeStore,
    intelligence: MemoryIntelligenceEngine,
    privacy: PrivacyEngine,
) -> MCPServer:
    """Create an MCPServer exposing ContextForge memory operations as MCP tools."""
    mcp = MCPServer("ContextForge")

    @mcp.tool()
    async def memory_create_session(name: str, author: str = "mcp_client") -> dict[str, Any]:
        """Create a new ContextForge memory session."""
        sess = await store.create_session(name, author=author)
        return sess.model_dump(mode="json")

    @mcp.tool()
    async def memory_commit(
        session_id: str,
        content: str,
        branch_name: str | None = None,
        facets: dict[str, Any] | None = None,
        tier: str = "KEEP",
        trust_level: str = "user",
        author: str = "mcp_client",
        topic_label: str = "mcp_commit",
    ) -> dict[str, Any]:
        """Commit a memory node (quarantines tool/external content away from KEEP anchors)."""
        node = apply_poisoning_quarantine(
            MemoryNodeCreate(
                content=content,
                facets=facets or {},
                tier=MemoryTier(tier),
                trust_level=TrustLevel(trust_level),
            )
        )
        cmt = await store.commit(
            session_id,
            branch_name=branch_name,
            adds=[node],
            topic_label=topic_label,
            trigger_reason="mcp_commit",
            author=author,
        )
        added_id = cmt.node_deltas[0].logical_node_id
        added = await store.get_node(session_id, added_id, branch_name=cmt.branch)
        if added.status.value == "active":
            await intelligence._index_node(session_id, cmt.branch, added)
        return cmt.model_dump(mode="json")

    @mcp.tool()
    async def memory_reconstruct(
        session_id: str,
        query: str,
        branch_name: str | None = None,
        token_budget: int = 600,
        route_override: str | None = None,
    ) -> dict[str, Any]:
        """Retrieve and reconstruct budgeted context with inclusion/drop explanations."""
        route = QueryRoute(route_override) if route_override else None
        res = await intelligence.retrieve_and_reconstruct(
            session_id,
            query,
            branch_name=branch_name,
            token_budget=token_budget,
            route_override=route,
        )
        return res.model_dump(mode="json")

    @mcp.tool()
    async def memory_inspect_nodes(
        session_id: str,
        branch_name: str | None = None,
        include_tombstoned: bool = False,
    ) -> list[dict[str, Any]]:
        """List subtree-isolated memory nodes visible on a branch."""
        nodes = await store.list_nodes(
            session_id,
            branch_name=branch_name,
            include_tombstoned=include_tombstoned,
        )
        return [n.model_dump(mode="json") for n in nodes]

    @mcp.tool()
    async def memory_edit_node(
        session_id: str,
        node_id: str,
        rationale: str,
        content: str | None = None,
        facets: dict[str, Any] | None = None,
        branch_name: str | None = None,
        author: str = "mcp_client",
    ) -> dict[str, Any]:
        """Edit a memory node incrementally with a logged rationale."""
        res = await store.edit_node(
            session_id,
            node_id,
            MemoryNodeUpdate(content=content, facets=facets),
            branch_name=branch_name,
            author=author,
            rationale=rationale,
        )
        return res.model_dump(mode="json")

    @mcp.tool()
    async def memory_rollback(
        session_id: str,
        target_commit_id: str,
        branch_name: str | None = None,
        author: str = "mcp_client",
        rationale: str = "MCP rollback",
    ) -> dict[str, Any]:
        """State-preserving rollback creating a new commit pointing to target_commit_id."""
        cmt = await store.rollback(
            session_id,
            target_commit_id,
            branch_name=branch_name,
            author=author,
            rationale=rationale,
        )
        return cmt.model_dump(mode="json")

    @mcp.tool()
    async def memory_purge_node(
        session_id: str,
        node_id: str,
        rationale: str = "MCP selective purge",
        actor: str = "mcp_client",
    ) -> dict[str, Any]:
        """Crypto-shred and tombstone a memory node."""
        res = await privacy.selective_purge(
            session_id, node_id, actor=actor, rationale=rationale
        )
        return res.model_dump(mode="json")

    @mcp.tool()
    async def memory_audit_log(
        session_id: str,
        logical_node_id: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Query the append-only audit trail."""
        entries = await store.get_audit_log(
            session_id, logical_node_id=logical_node_id, limit=limit
        )
        return [e.model_dump(mode="json") for e in entries]

    @mcp.tool()
    async def memory_list_held_conflicts(
        session_id: str, branch_name: str | None = None
    ) -> list[dict[str, Any]]:
        """List contradicting commits held as pending for user resolution."""
        held = await intelligence.list_held_commits(session_id, branch_name=branch_name)
        return [h.model_dump(mode="json") for h in held]

    return mcp
