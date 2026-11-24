"""The built-in agents loaded at startup (single source for the catalog)."""
from app.agents.base import BaseAgent
from app.agents.data_analyst import DataAnalystAgent
from app.agents.incident import (
    AnomalyDetectionAgent, DataQualityAgent, ReportAgent, ResearchAgent, RiskAnalysisAgent, StatisticalAnalysisAgent,
    VerificationAgent,
)


def builtin_agents() -> list[BaseAgent]:
    return [
        DataAnalystAgent(), DataQualityAgent(), AnomalyDetectionAgent(), StatisticalAnalysisAgent(),
        VerificationAgent(), RiskAnalysisAgent(), ResearchAgent(), ReportAgent(),
    ]
