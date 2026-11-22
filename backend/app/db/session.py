"""Async engine / session management."""
from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def make_engine(url: str, *, pool_size: int = 10, echo: bool = False) -> AsyncEngine:
    # Bounded connect timeout so startup/readiness fail fast instead of hanging on an unreachable host.
    return create_async_engine(url, pool_size=pool_size, pool_pre_ping=True, echo=echo,
                               connect_args={"timeout": 5})


def get_engine() -> AsyncEngine:
    global _engine, _sessionmaker
    if _engine is None:
        _engine = make_engine(settings.DATABASE_URL, pool_size=settings.DB_POOL_SIZE, echo=settings.DB_ECHO)
        _sessionmaker = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    get_engine()
    assert _sessionmaker is not None
    return _sessionmaker


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session per request, committed by the caller."""
    async with get_sessionmaker()() as session:
        yield session


async def dispose_engine() -> None:
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
    _engine, _sessionmaker = None, None


async def database_status(engine: AsyncEngine | None = None) -> dict[str, str | bool | None]:
    """Readiness probe: connectivity plus the applied Alembic revision."""
    engine = engine or get_engine()
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            revision = None
            has_table = (
                await conn.execute(text("SELECT to_regclass('public.alembic_version') IS NOT NULL"))
            ).scalar_one()
            if has_table:
                revision = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one_or_none()
        return {"ok": revision is not None, "reachable": True, "revision": revision, "error": None}
    except Exception as exc:  # noqa: BLE001 — report any connectivity failure
        return {"ok": False, "reachable": False, "revision": None, "error": type(exc).__name__}
