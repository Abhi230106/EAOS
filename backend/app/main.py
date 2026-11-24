from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.db.session import dispose_engine
from app.api.routes import router
from app.api.errors import install_error_handlers
from app.api.v1.agents import router as v1_agents_router
from app.api.v1.runs import router as v1_runs_router
from app.api.v1.selection import router as v1_selection_router
from app.api.v1.llm import router as v1_llm_router
from app.api.v1.stream import router as v1_stream_router
from app.api.v1.system import router as v1_system_router
from app.llm.gateway import close_llm_gateway
from app.telemetry import otel
from app.agents.builtin import builtin_agents
from app.db.session import get_sessionmaker
from app.registry.catalog import agent_catalog
from app.registry.registry import agent_registry
from app.runtime.run_manager import run_manager

configure_logging(settings.LOG_LEVEL, settings.LOG_FORMAT)
logger = get_logger(__name__)


async def _sync_registry() -> None:
    """Persist built-in contracts and run health checks. The app still starts if the DB is down."""
    try:
        async with get_sessionmaker()() as session:
            result = await agent_catalog.sync_to_db(session)
            checks = await agent_catalog.check_all(session)
            await session.commit()
        logger.info("registry persisted", extra={"synced": len(result["synced"]),
                                                 "orphaned": len(result["orphaned"]),
                                                 "health_checks": len(checks)})
    except Exception as exc:  # noqa: BLE001
        logger.warning("registry not persisted; /api/v1 will report the database as unavailable",
                       extra={"error": f"{type(exc).__name__}: {exc}"})


async def _recover_runs() -> None:
    """Runs left RUNNING by a previous process are marked FAILED (not resumed)."""
    try:
        await run_manager.recover_interrupted()
    except Exception as exc:  # noqa: BLE001
        logger.warning("interrupted-run recovery skipped", extra={"error": f"{type(exc).__name__}: {exc}"})


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Built-in agents go into both the legacy in-memory registry (used by the
    # legacy /orchestrate engine) and the catalog (executable implementations
    # for the DB-backed registry). Idempotent across repeated lifespans (tests).
    for agent in builtin_agents():
        agent_registry.register_agent(agent)
        if agent_catalog.get(agent.id) is None:
            agent_catalog.add(agent)
    logger.info("agents registered", extra={"agent_count": len(agent_registry.list_agents())})
    otel.configure()
    await _sync_registry()
    await _recover_runs()
    yield
    await run_manager.shutdown()  # cancels in-flight runs and records why
    await close_llm_gateway()
    otel.shutdown()
    await dispose_engine()

app = FastAPI(
    title="Enterprise Agent Orchestration System (EAOS)",
    description="Control Plane API for Phase 1 Multi-Agent Orchestration Engine",
    version="1.0.0",
    lifespan=lifespan
)

# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

install_error_handlers(app)

# Legacy (unversioned) routes used by the current UI; deprecated, removed in Stage 10.
app.include_router(router)
app.include_router(v1_agents_router, prefix="/api/v1")
app.include_router(v1_runs_router, prefix="/api/v1")
app.include_router(v1_selection_router, prefix="/api/v1")
app.include_router(v1_llm_router, prefix="/api/v1")
app.include_router(v1_stream_router, prefix="/api/v1")
app.include_router(v1_system_router, prefix="/api/v1")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host=settings.HOST, port=settings.PORT, reload=True)
