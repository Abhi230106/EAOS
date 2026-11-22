"""The built-in agents loaded at startup (single source for both registries)."""
from app.agents.base import BaseAgent
from app.agents.initial_agents import (
    AnomalyDetectionAgent, CoordinatorSynthesisAgent, DataAnalystAgent, DataQualityAgent, ReportAgent,
    ResearchAgent, RiskAnalysisAgent, StatisticalAnalysisAgent, TextSummarizerAgent, VerificationAgent,
    VisualizationAgent,
)


def builtin_agents() -> list[BaseAgent]:
    return [
        DataAnalystAgent(), AnomalyDetectionAgent(), StatisticalAnalysisAgent(), ResearchAgent(),
        VerificationAgent(), RiskAnalysisAgent(), ReportAgent(), DataQualityAgent(), VisualizationAgent(),
        CoordinatorSynthesisAgent(), TextSummarizerAgent(),
    ]
