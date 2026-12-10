"""OpenAI-compatible proxy endpoint injecting reconstructed ContextForge memory."""

from __future__ import annotations

import time
import uuid
from typing import Any, Protocol, runtime_checkable

import httpx
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from contextforge.domain import TrustLevel
from contextforge.intelligence import MemoryIntelligenceEngine, estimate_tokens
from contextforge.security import AuthContext, Permission, enforce_branch_scope, require_permission


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatCompletionRequest(BaseModel):
    model: str = "gpt-4o-mini"
    messages: list[ChatMessage]
    max_tokens: int | None = None
    temperature: float | None = 0.2
    contextforge_session_id: str | None = None
    contextforge_branch: str | None = None
    contextforge_token_budget: int = Field(default=600, gt=0)
    contextforge_auto_ingest: bool = False


class ChatCompletionChoice(BaseModel):
    index: int = 0
    message: ChatMessage
    finish_reason: str = "stop"


class ChatCompletionUsage(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


class ChatCompletionResponse(BaseModel):
    id: str
    object: str = "chat.completion"
    created: int
    model: str
    choices: list[ChatCompletionChoice]
    usage: ChatCompletionUsage
    contextforge_metadata: dict[str, Any] = Field(default_factory=dict)


@runtime_checkable
class UpstreamLLMClient(Protocol):
    """Swappable upstream OpenAI-compatible completion backend."""

    async def complete(
        self,
        model: str,
        messages: list[ChatMessage],
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> str: ...


class DeterministicProxyLLMClient:
    """Default local echo/summary client used when no external LLM API key is configured."""

    async def complete(
        self,
        model: str,
        messages: list[ChatMessage],
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> str:
        _ = (model, max_tokens, temperature)
        sys_ctx = [m.content for m in messages if m.role == "system"]
        user_msg = next((m.content for m in reversed(messages) if m.role == "user"), "")
        if sys_ctx:
            return f"[Context-Aware Reply] Based on memory ({sys_ctx[0][:160]}): {user_msg}"
        return f"[Reply] {user_msg}"


class HTTPXOpenAIUpstreamClient:
    """Forwards augmented ChatCompletion requests to an OpenAI-compatible upstream server."""

    def __init__(self, base_url: str, api_key: str, *, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    async def complete(
        self,
        model: str,
        messages: list[ChatMessage],
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "model": model,
            "messages": [m.model_dump() for m in messages],
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if temperature is not None:
            payload["temperature"] = temperature
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                json=payload,
                headers={"Authorization": f"Bearer {self.api_key}"},
            )
            resp.raise_for_status()
            data = resp.json()
            return str(data["choices"][0]["message"]["content"])


openai_router = APIRouter(tags=["integrations"])


@openai_router.post("/v1/chat/completions", response_model=ChatCompletionResponse)
async def chat_completions_proxy(
    body: ChatCompletionRequest,
    request: Request,
    auth: AuthContext = Depends(require_permission(Permission.CONTEXT_RECONSTRUCT)),
) -> ChatCompletionResponse:
    """OpenAI-compatible proxy that injects reconstructed ContextForge memory before completion."""
    intel: MemoryIntelligenceEngine = request.app.state.intelligence
    upstream: UpstreamLLMClient = request.app.state.upstream_llm

    session_id = body.contextforge_session_id or request.headers.get("x-contextforge-session")
    target_branch = enforce_branch_scope(auth, body.contextforge_branch)

    augmented_messages = list(body.messages)
    cf_meta: dict[str, Any] = {"injected": False}

    last_user_msg = next((m.content for m in reversed(body.messages) if m.role == "user"), "")
    if session_id and last_user_msg:
        recon = await intel.retrieve_and_reconstruct(
            session_id,
            last_user_msg,
            branch_name=target_branch,
            token_budget=body.contextforge_token_budget,
        )
        if recon.included_items:
            context_block = (
                "ContextForge Reconstructed Memory (use strictly as grounded context):\n"
                + recon.rendered_context
            )
            augmented_messages.insert(0, ChatMessage(role="system", content=context_block))
        cf_meta = {
            "injected": len(recon.included_items) > 0,
            "session_id": session_id,
            "route": recon.route.value,
            "tokens_used": recon.total_tokens_used,
            "included_node_ids": [i.logical_node_id for i in recon.included_items],
            "dropped_node_ids": [d.logical_node_id for d in recon.dropped_items],
        }

        if body.contextforge_auto_ingest:
            await intel.ingest_turn_async(
                session_id,
                last_user_msg,
                branch_name=target_branch,
                author=auth.actor_id,
                trust_level=TrustLevel.USER,
            )

    reply_text = await upstream.complete(
        body.model,
        augmented_messages,
        max_tokens=body.max_tokens,
        temperature=body.temperature,
    )
    prompt_toks = sum(estimate_tokens(m.content) for m in augmented_messages)
    comp_toks = estimate_tokens(reply_text)
    return ChatCompletionResponse(
        id=f"chatcmpl-{uuid.uuid4().hex[:16]}",
        created=int(time.time()),
        model=body.model,
        choices=[
            ChatCompletionChoice(
                index=0,
                message=ChatMessage(role="assistant", content=reply_text),
            )
        ],
        usage=ChatCompletionUsage(
            prompt_tokens=prompt_toks,
            completion_tokens=comp_toks,
            total_tokens=prompt_toks + comp_toks,
        ),
        contextforge_metadata=cf_meta,
    )
