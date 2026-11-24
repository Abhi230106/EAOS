"""The built-in agents loaded at startup (single source for both registries).

The incident agents are v1 subclasses of the legacy classes (same ids; the legacy
``execute`` used by /orchestrate is inherited unchanged). Visualization,
Coordinator and Text Summarizer have no v1 ``run`` (D-10, D-09), so v1 selection
rejects them as "not ported"; they remain for the legacy path only.
"""
from app.agents.base import BaseAgent
from app.agents.incident import (
    AnomalyDetectionV1, DataQualityV1, ReportV1, ResearchV1, RiskAnalysisV1, StatisticalAnalysisV1, VerificationV1,
)
from app.agents.initial_agents import (
    CoordinatorSynthesisAgent, DataAnalystAgent, TextSummarizerAgent, VisualizationAgent,
)


def builtin_agents() -> list[BaseAgent]:
    return [
        DataAnalystAgent(), AnomalyDetectionV1(), StatisticalAnalysisV1(), ResearchV1(),
        VerificationV1(), RiskAnalysisV1(), ReportV1(), DataQualityV1(), VisualizationAgent(),
        CoordinatorSynthesisAgent(), TextSummarizerAgent(),
    ]
