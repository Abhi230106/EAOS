"""Shared fixtures. Database tests use TEST_DATABASE_URL (never the dev database).

The schema is rebuilt once per session through the real Alembic migration
(downgrade to base, upgrade to head), so every test run also exercises both
migration directions. If Postgres is unreachable, ``db`` tests are skipped with
a clear reason; everything else still runs.
"""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.db.base import Base

BACKEND_DIR = Path(__file__).resolve().parents[1]

# The app (and its startup registry sync) must never write to the development
# database during tests: point it at the test database for the whole session.
_DEV_DATABASE_URL = settings.DATABASE_URL
if settings.TEST_DATABASE_URL == _DEV_DATABASE_URL:
    raise RuntimeError("TEST_DATABASE_URL must differ from DATABASE_URL")
settings.DATABASE_URL = settings.TEST_DATABASE_URL


def _alembic_config(url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.attributes["db_url"] = url
    cfg.attributes["skip_logging_config"] = True
    return cfg


async def _reachable(url: str) -> str | None:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return None
    except Exception as exc:  # noqa: BLE001
        return f"{type(exc).__name__}: {exc}"
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
def test_db_url() -> str:
    url = settings.TEST_DATABASE_URL
    problem = asyncio.run(_reachable(url))
    if problem:
        pytest.skip(f"PostgreSQL test database unreachable ({problem}). Run: docker compose up -d postgres")
    cfg = _alembic_config(url)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    return url


async def _truncate_all(engine) -> None:
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


@pytest.fixture
async def db_engine(test_db_url):
    """Empty test database before and after each test (app startup may have written rows)."""
    engine = create_async_engine(test_db_url)
    await _truncate_all(engine)
    yield engine
    await _truncate_all(engine)
    await engine.dispose()


@pytest.fixture
def sessionmaker(db_engine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(db_engine, expire_on_commit=False)


@pytest.fixture
async def session(sessionmaker) -> AsyncIterator[AsyncSession]:
    async with sessionmaker() as s:
        yield s
