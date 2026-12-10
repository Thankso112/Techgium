"""Integration adapters: OpenAI proxy, MCP server, LangChain, AutoGen, CrewAI."""

from contextforge.integrations.adapters import (
    ContextForgeAutoGenMemory,
    ContextForgeCrewAIMemory,
    ContextForgeLangChainMemory,
)
from contextforge.integrations.mcp_server import create_mcp_server
from contextforge.integrations.openai_proxy import (
    ChatCompletionRequest,
    ChatCompletionResponse,
    ChatMessage,
    DeterministicProxyLLMClient,
    HTTPXOpenAIUpstreamClient,
    UpstreamLLMClient,
    openai_router,
)

__all__ = [
    "ChatCompletionRequest",
    "ChatCompletionResponse",
    "ChatMessage",
    "ContextForgeAutoGenMemory",
    "ContextForgeCrewAIMemory",
    "ContextForgeLangChainMemory",
    "DeterministicProxyLLMClient",
    "HTTPXOpenAIUpstreamClient",
    "UpstreamLLMClient",
    "create_mcp_server",
    "openai_router",
]
