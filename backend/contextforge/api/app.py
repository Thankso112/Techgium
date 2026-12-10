"""FastAPI application factory unifying Parts A, B, C, and the integrated Web UI."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from contextforge.api.routes import router as api_router
from contextforge.config import Settings
from contextforge.domain.interfaces import CryptoProvider, HierarchySummarizer
from contextforge.integrations.openai_proxy import UpstreamLLMClient, openai_router
from contextforge.intelligence.interfaces import (
    EmbeddingProvider,
    NLIModel,
    VectorStoreAdapter,
)
from contextforge.runtime import build_runtime
from contextforge.security.rbac import AuthManager, get_auth_manager_placeholder

_WEB_INDEX = Path(__file__).resolve().parent.parent / "web" / "index.html"


class ApiPrefixAliasMiddleware:
    """Supports frontend VITE_API_BASE=/api with or without /v1 stripping."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket"):
            path: str = scope.get("path", "")
            if path.startswith("/api/"):
                suffix = path[4:]
                if suffix in ("/health", "/docs", "/redoc", "/openapi.json") or suffix.startswith(
                    ("/v1/", "/ws")
                ):
                    scope = dict(scope, path=suffix)
                else:
                    scope = dict(scope, path=f"/v1{suffix}")
        await self.app(scope, receive, send)


def create_app(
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
) -> FastAPI:
    """Construct an async FastAPI app wired via ContextForgeRuntime (Parts A+B+C+UI)."""
    runtime = build_runtime(
        settings=settings,
        crypto=crypto,
        summarizer=summarizer,
        embedder=embedder,
        nli_model=nli_model,
        vector_store=vector_store,
        auth_manager=auth_manager,
        upstream_llm=upstream_llm,
        bootstrap_admin_token=bootstrap_admin_token or (settings or Settings()).bootstrap_admin_token,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await runtime.initialize()
        # Local developer experience: create an empty workspace on first run so the
        # real frontend has a selectable session. No mock memory records are inserted.
        if runtime.settings.enable_demo_bootstrap and not await runtime.store.list_sessions():
            await runtime.store.create_session(
                "ContextForge Workspace",
                author="admin",
                session_id="contextforge-local-workspace",
                metadata={"description": "Local ContextForge workspace"},
            )
        app.state.runtime = runtime
        app.state.settings = runtime.settings
        app.state.db = runtime.db
        app.state.store = runtime.store
        app.state.intelligence = runtime.intelligence
        app.state.privacy = runtime.privacy
        app.state.event_bus = runtime.event_bus
        app.state.auth_manager = runtime.auth_manager
        app.state.upstream_llm = runtime.upstream_llm
        app.state.mcp_server = runtime.mcp_server
        try:
            yield
        finally:
            await runtime.shutdown()

    app = FastAPI(
        title=runtime.settings.app_name,
        version="1.0.0",
        description="Model-agnostic, user-controllable context memory service (Parts A, B, C).",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=runtime.settings.cors_origins,
        allow_origin_regex=runtime.settings.cors_origin_regex,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(ApiPrefixAliasMiddleware)

    app.dependency_overrides[get_auth_manager_placeholder] = lambda: runtime.auth_manager
    app.include_router(api_router)
    app.include_router(openai_router)

    @app.get("/", include_in_schema=False)
    async def web_ui(request: Request):
        if not request.app.state.settings.enable_demo_ui or not _WEB_INDEX.exists():
            return JSONResponse({"service": request.app.state.settings.app_name, "docs": "/docs"})
        return FileResponse(_WEB_INDEX, media_type="text/html")

    @app.get("/health", tags=["system"])
    async def health(request: Request) -> dict[str, str]:
        return {
            "status": "ok",
            "service": request.app.state.settings.app_name,
            "backend": "sqlite" if request.app.state.db.is_sqlite else "postgres",
            "vector_store": request.app.state.settings.vector_store_backend,
        }

    return app


# ASGI entry point used by the documented local development command.
app = create_app()
