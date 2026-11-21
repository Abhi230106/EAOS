from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.db.session import dispose_engine
from app.api.routes import router
from app.registry.registry import agent_registry
from app.agents.initial_agents import (
    DataAnalystAgent, AnomalyDetectionAgent, StatisticalAnalysisAgent,
    ResearchAgent, VerificationAgent, RiskAnalysisAgent,
    ReportAgent, DataQualityAgent, VisualizationAgent, CoordinatorSynthesisAgent,
    TextSummarizerAgent
)

configure_logging(settings.LOG_LEVEL, settings.LOG_FORMAT)
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Register core specialized agents on startup
    agent_registry.register_agent(DataAnalystAgent())
    agent_registry.register_agent(AnomalyDetectionAgent())
    agent_registry.register_agent(StatisticalAnalysisAgent())
    agent_registry.register_agent(ResearchAgent())
    agent_registry.register_agent(VerificationAgent())
    agent_registry.register_agent(RiskAnalysisAgent())
    agent_registry.register_agent(ReportAgent())
    agent_registry.register_agent(DataQualityAgent())
    agent_registry.register_agent(VisualizationAgent())
    agent_registry.register_agent(CoordinatorSynthesisAgent())
    agent_registry.register_agent(TextSummarizerAgent())
    logger.info("agents registered", extra={"agent_count": len(agent_registry.list_agents())})
    yield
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

# Attach API routes
app.include_router(router)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host=settings.HOST, port=settings.PORT, reload=True)
