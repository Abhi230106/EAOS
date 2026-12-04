from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.db.session import dispose_engine
from app.api.health import router as health_router
from app.api.errors import install_error_handlers
from app.api.v1.agents import router as v1_agents_router
from app.api.v1.runs import router as v1_runs_router
from app.api.v1.selection import router as v1_selection_router
from app.api.v1.llm import router as v1_llm_router
from app.api.v1.stream import router as v1_stream_router
from app.api.v1.system import router as v1_system_router
from app.api.v1.auth import router as v1_auth_router
from app.api.v1.explain import router as v1_explain_router
from app.core.auth import require_principal
from app.llm.gateway import close_llm_gateway
from app.telemetry import otel
from app.agents.builtin import builtin_agents
from app.db.session import get_sessionmaker
from app.registry.catalog import agent_catalog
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
    # Built-in implementations into the catalog (idempotent across repeated lifespans in tests);
    # _sync_registry then persists their contracts and health.
    for agent in builtin_agents():
        if agent_catalog.get(agent.id) is None:
            agent_catalog.add(agent)
    logger.info("agents registered", extra={"agent_count": len(agent_catalog.keys())})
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
    description="Control plane for multi-agent workflows: registry, planning, routing, runtime, telemetry (/api/v1).",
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

app.include_router(health_router)
# Public: health probes and auth status. Everything else under /api/v1 requires an API key when
# keys are configured (D-28); WebSocket streams check the key in their handshake (api/v1/stream.py).
app.include_router(v1_auth_router, prefix="/api/v1")
_protected = [Depends(require_principal)]
for _router in (v1_agents_router, v1_runs_router, v1_selection_router, v1_llm_router, v1_system_router, v1_explain_router):
    app.include_router(_router, prefix="/api/v1", dependencies=_protected)
app.include_router(v1_stream_router, prefix="/api/v1")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host=settings.HOST, port=settings.PORT, reload=True)
