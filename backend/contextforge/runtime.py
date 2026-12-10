"""Unified ContextForgeRuntime composition root integrating Parts A, B, and C."""

from __future__ import annotations

from dataclasses import dataclass

from mcp.server.mcpserver import MCPServer

from contextforge.api.events import WebSocketEventBus
from contextforge.config import Settings
from contextforge.db.base import DatabaseManager
from contextforge.domain.interfaces import CryptoProvider, HierarchySummarizer
from contextforge.integrations.mcp_server import create_mcp_server
from contextforge.integrations.openai_proxy import (
    DeterministicProxyLLMClient,
    HTTPXOpenAIUpstreamClient,
    UpstreamLLMClient,
)
from contextforge.intelligence.embeddings import (
    DeterministicHashEmbeddingProvider,
    SentenceTransformerEmbeddingProvider,
)
from contextforge.intelligence.engine import MemoryIntelligenceEngine
from contextforge.intelligence.interfaces import (
    EmbeddingProvider,
    NLIModel,
    VectorStoreAdapter,
)
from contextforge.intelligence.nli import DeBERTaNLIModel, MockNLIModel
from contextforge.intelligence.vector_stores import (
    ChromaVectorStoreAdapter,
    InMemoryVectorStoreAdapter,
    QdrantVectorStoreAdapter,
)
from contextforge.privacy.privacy_engine import PrivacyEngine
from contextforge.security.rbac import AuthManager, Role
from contextforge.services.dag_store import ContextForgeStore


@dataclass
class ContextForgeRuntime:
    """Single cohesive runtime assembling Part A store, Part B intelligence, and Part C API/Privacy/MCP."""

    settings: Settings
    db: DatabaseManager
    store: ContextForgeStore
    intelligence: MemoryIntelligenceEngine
    privacy: PrivacyEngine
    auth_manager: AuthManager
    event_bus: WebSocketEventBus
    upstream_llm: UpstreamLLMClient
    mcp_server: MCPServer

    async def initialize(self) -> None:
        await self.db.init_schema()

    async def shutdown(self) -> None:
        await self.db.dispose()


def _build_vector_store(settings: Settings, dimension: int) -> VectorStoreAdapter:
    backend = settings.vector_store_backend.lower().strip()
    if backend == "chroma":
        return ChromaVectorStoreAdapter(persist_directory=settings.chroma_persist_dir)
    if backend == "qdrant":
        return QdrantVectorStoreAdapter(
            vector_size=dimension,
            location=settings.qdrant_location,
            url=settings.qdrant_url,
        )
    return InMemoryVectorStoreAdapter()


def build_runtime(
    settings: Settings | None = None,
    *,
    crypto: CryptoProvider | None = None,
    summarizer: HierarchySummarizer | None = None,
    embedder: EmbeddingProvider | None = None,
    nli_model: NLIModel | None = None,
    vector_store: VectorStoreAdapter | None = None,
    auth_manager: AuthManager | None = None,
    upstream_llm: UpstreamLLMClient | None = None,
    bootstrap_admin_token: str | None = None,
) -> ContextForgeRuntime:
    """Build a fully wired ContextForgeRuntime across Parts A, B, and C."""
    cfg = settings or Settings()
    db_manager = DatabaseManager(cfg.database_url, echo=cfg.sql_echo)
    store = ContextForgeStore(db=db_manager, crypto=crypto, summarizer=summarizer)

    if embedder is not None:
        resolved_embedder = embedder
    elif cfg.use_real_models:
        resolved_embedder = SentenceTransformerEmbeddingProvider(cfg.embedding_model_name)
    else:
        resolved_embedder = DeterministicHashEmbeddingProvider()

    if nli_model is not None:
        resolved_nli = nli_model
    elif cfg.use_real_models:
        resolved_nli = DeBERTaNLIModel(cfg.nli_model_name)
    else:
        resolved_nli = MockNLIModel()

    if vector_store is not None:
        resolved_vstore = vector_store
    else:
        resolved_vstore = _build_vector_store(cfg, resolved_embedder.dimension)

    intelligence = MemoryIntelligenceEngine(
        store=store,
        embedder=resolved_embedder,
        nli_model=resolved_nli,
        vector_store=resolved_vstore,
    )
    privacy = PrivacyEngine(store=store, intelligence=intelligence)
    event_bus = WebSocketEventBus()

    auth_mgr = auth_manager or AuthManager()
    if bootstrap_admin_token:
        auth_mgr.issue_token("admin", Role.ADMIN, token=bootstrap_admin_token)

    if upstream_llm is not None:
        resolved_llm = upstream_llm
    elif cfg.upstream_openai_base_url and cfg.upstream_openai_api_key:
        resolved_llm = HTTPXOpenAIUpstreamClient(
            base_url=cfg.upstream_openai_base_url,
            api_key=cfg.upstream_openai_api_key,
        )
    else:
        resolved_llm = DeterministicProxyLLMClient()

    mcp_srv = create_mcp_server(store, intelligence, privacy)

    return ContextForgeRuntime(
        settings=cfg,
        db=db_manager,
        store=store,
        intelligence=intelligence,
        privacy=privacy,
        auth_manager=auth_mgr,
        event_bus=event_bus,
        upstream_llm=resolved_llm,
        mcp_server=mcp_srv,
    )
