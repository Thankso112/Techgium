"""Configuration settings for ContextForge (Parts A, B, and C)."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings with swappable DB, vector store, embeddings/NLI, and upstream LLM."""

    model_config = SettingsConfigDict(
        env_prefix="CONTEXTFORGE_",
        env_file=".env",
        extra="ignore",
    )

    app_name: str = "ContextForge"
    database_url: str = Field(
        default="sqlite+aiosqlite:///./contextforge.db",
        description="Async SQLAlchemy URL (e.g., sqlite+aiosqlite:///... or postgresql+asyncpg://...)",
    )
    sql_echo: bool = False
    default_branch: str = "main"
    default_author: str = "system"

    # Part B swappable intelligence & vector store config
    vector_store_backend: str = Field(
        default="memory",
        description="Vector store adapter: 'memory' | 'chroma' | 'qdrant'",
    )
    chroma_persist_dir: str | None = None
    qdrant_location: str = ":memory:"
    qdrant_url: str | None = None
    use_real_models: bool = Field(
        default=False,
        description="When True, loads SentenceTransformer + DeBERTa-v3 NLI instead of deterministic stubs.",
    )
    embedding_model_name: str = "sentence-transformers/all-MiniLM-L6-v2"
    nli_model_name: str = "cross-encoder/nli-deberta-v3-xsmall"

    # Part C integrations & web UI config
    upstream_openai_base_url: str | None = None
    upstream_openai_api_key: str | None = None
    enable_demo_ui: bool = True
    bootstrap_admin_token: str | None = Field(default=None, description="Local admin API token; set via CONTEXTFORGE_BOOTSTRAP_ADMIN_TOKEN.")
    enable_demo_bootstrap: bool = False
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ],
        description=(
            "Allowed CORS origins for the separately hosted frontend. Set "
            "CONTEXTFORGE_CORS_ORIGINS to a comma-separated list or a JSON array, "
            "e.g. https://app.example.com,https://staging.example.com"
        ),
    )
    cors_origin_regex: str | None = Field(
        default=None,
        description="Optional regex of additional allowed origins, e.g. https://.*\\.vercel\\.app",
    )

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, v: object) -> object:
        """Accept 'a,b' and '["a","b"]' as well as real lists; strip trailing slashes."""
        if isinstance(v, str):
            raw = v.strip()
            if raw.startswith("["):
                import json

                v = json.loads(raw)
            else:
                v = [x for x in raw.split(",")]
        if isinstance(v, (list, tuple)):
            return [str(x).strip().rstrip("/") for x in v if str(x).strip()]
        return v
