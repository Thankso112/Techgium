"""Async SQLAlchemy engine, session factory, and schema initialization."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Declarative base for all ContextForge ORM tables."""


class DatabaseManager:
    """Manages async SQLAlchemy engine and sessions for SQLite or Postgres."""

    def __init__(self, database_url: str, *, echo: bool = False) -> None:
        self.database_url = database_url
        self.is_sqlite = database_url.startswith("sqlite")
        connect_args = {"check_same_thread": False} if self.is_sqlite else {}
        self.engine: AsyncEngine = create_async_engine(
            database_url,
            echo=echo,
            connect_args=connect_args,
            future=True,
        )
        if self.is_sqlite:
            @event.listens_for(self.engine.sync_engine, "connect")
            def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON;")
                cursor.execute("PRAGMA journal_mode=WAL;")
                cursor.close()

        self.session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
            bind=self.engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )

    async def init_schema(self) -> None:
        """Create tables and install append-only guards on audit_log."""
        # Import tables so metadata is populated before create_all.
        import contextforge.db.tables  # noqa: F401

        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            if self.is_sqlite:
                await conn.execute(
                    text(
                        """
                        CREATE TRIGGER IF NOT EXISTS trg_audit_log_no_update
                        BEFORE UPDATE ON audit_log
                        BEGIN
                            SELECT RAISE(ABORT, 'audit_log is append-only: updates are forbidden');
                        END;
                        """
                    )
                )
                await conn.execute(
                    text(
                        """
                        CREATE TRIGGER IF NOT EXISTS trg_audit_log_no_delete
                        BEFORE DELETE ON audit_log
                        BEGIN
                            SELECT RAISE(ABORT, 'audit_log is append-only: deletes are forbidden');
                        END;
                        """
                    )
                )

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """Yield a transactional async session."""
        async with self.session_factory() as db_session:
            try:
                yield db_session
                await db_session.commit()
            except Exception:
                await db_session.rollback()
                raise

    async def dispose(self) -> None:
        """Close connection pool."""
        await self.engine.dispose()
