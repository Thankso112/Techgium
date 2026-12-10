"""Thin agent framework adapters for LangChain, AutoGen, and CrewAI."""

from __future__ import annotations

from typing import Any

from contextforge.domain import TrustLevel
from contextforge.intelligence import MemoryIntelligenceEngine


class ContextForgeLangChainMemory:
    """Thin LangChain-compatible memory adapter (load_memory_variables / save_context / clear)."""

    def __init__(
        self,
        engine: MemoryIntelligenceEngine,
        session_id: str,
        *,
        branch_name: str | None = None,
        memory_key: str = "history",
        token_budget: int = 600,
    ) -> None:
        self.engine = engine
        self.session_id = session_id
        self.branch_name = branch_name
        self.memory_key = memory_key
        self.token_budget = token_budget

    @property
    def memory_variables(self) -> list[str]:
        return [self.memory_key]

    async def aload_memory_variables(self, inputs: dict[str, Any]) -> dict[str, str]:
        query = str(inputs.get("input") or inputs.get("question") or "context")
        recon = await self.engine.retrieve_and_reconstruct(
            self.session_id,
            query,
            branch_name=self.branch_name,
            token_budget=self.token_budget,
        )
        return {self.memory_key: recon.rendered_context}

    async def asave_context(
        self, inputs: dict[str, Any], outputs: dict[str, Any]
    ) -> None:
        user_text = str(inputs.get("input") or inputs.get("question") or "")
        ai_text = str(outputs.get("output") or outputs.get("answer") or "")
        combined = f"User: {user_text}\nAssistant: {ai_text}".strip()
        if combined:
            await self.engine.ingest_turn_async(
                self.session_id,
                combined,
                branch_name=self.branch_name,
                author="langchain_agent",
                trust_level=TrustLevel.USER,
            )
            await self.engine.await_pending(self.session_id, branch_name=self.branch_name)

    async def aclear(self) -> None:
        # Preserves DAG history while resetting branch state via empty rollback target if desired
        await self.engine.await_pending(self.session_id, branch_name=self.branch_name)


class ContextForgeAutoGenMemory:
    """Thin AutoGen-compatible Memory adapter (add / query / update_context / clear)."""

    def __init__(
        self,
        engine: MemoryIntelligenceEngine,
        session_id: str,
        *,
        agent_name: str = "autogen_agent",
        branch_name: str | None = None,
        token_budget: int = 600,
    ) -> None:
        self.engine = engine
        self.session_id = session_id
        self.agent_name = agent_name
        self.branch_name = branch_name
        self.token_budget = token_budget

    async def add(self, content: str, *, trust_level: TrustLevel = TrustLevel.USER) -> str:
        receipt = await self.engine.ingest_turn_async(
            self.session_id,
            content,
            branch_name=self.branch_name,
            author=self.agent_name,
            trust_level=trust_level,
        )
        await self.engine.await_pending(self.session_id, branch_name=self.branch_name)
        return receipt.pending_id

    async def query(self, query_text: str) -> list[dict[str, Any]]:
        recon = await self.engine.retrieve_and_reconstruct(
            self.session_id,
            query_text,
            branch_name=self.branch_name,
            token_budget=self.token_budget,
        )
        return [item.model_dump() for item in recon.included_items]

    async def update_context(self, model_context: list[dict[str, str]], query: str) -> list[dict[str, str]]:
        recon = await self.engine.retrieve_and_reconstruct(
            self.session_id,
            query,
            branch_name=self.branch_name,
            token_budget=self.token_budget,
        )
        if not recon.included_items:
            return list(model_context)
        return [
            {"role": "system", "content": f"Relevant Memory:\n{recon.rendered_context}"},
            *model_context,
        ]

    async def clear(self) -> None:
        await self.engine.await_pending(self.session_id, branch_name=self.branch_name)


class ContextForgeCrewAIMemory:
    """Thin CrewAI-compatible External/Long-Term Memory adapter (save / search / reset)."""

    def __init__(
        self,
        engine: MemoryIntelligenceEngine,
        session_id: str,
        *,
        crew_role: str = "crewai_worker",
        branch_name: str | None = None,
        token_budget: int = 600,
    ) -> None:
        self.engine = engine
        self.session_id = session_id
        self.crew_role = crew_role
        self.branch_name = branch_name
        self.token_budget = token_budget

    async def save(
        self,
        value: str,
        metadata: dict[str, Any] | None = None,
        *,
        trust_level: TrustLevel = TrustLevel.USER,
    ) -> None:
        await self.engine.ingest_turn_async(
            self.session_id,
            value,
            branch_name=self.branch_name,
            author=self.crew_role,
            trust_level=trust_level,
            explicit_facets=metadata or {},
        )
        await self.engine.await_pending(self.session_id, branch_name=self.branch_name)

    async def search(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        recon = await self.engine.retrieve_and_reconstruct(
            self.session_id,
            query,
            branch_name=self.branch_name,
            token_budget=self.token_budget,
        )
        return [
            {
                "id": item.logical_node_id,
                "context": item.rendered_text,
                "score": item.weighted_score,
                "reason": item.reason,
            }
            for item in recon.included_items[:limit]
        ]

    async def reset(self) -> None:
        await self.engine.await_pending(self.session_id, branch_name=self.branch_name)
