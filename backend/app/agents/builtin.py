"""The built-in agents loaded at startup (single source for the catalog). See docs/agents.md."""
from app.agents.base import BaseAgent
from app.core.config import settings
from app.agents.data_analyst import DataAnalystAgent
from app.agents.documents import TextSummarizerAgent
from app.agents.incident import (
    AnomalyDetectionAgent, DataQualityAgent, ReportAgent, ResearchAgent, RiskAnalysisAgent, StatisticalAnalysisAgent,
    VerificationAgent,
)
from app.agents.operations import AccessReviewerAgent, CapacityPlannerAgent, DoraMetricsAgent, FinOpsAgent
from app.agents.release import (
    APIContractGuardianAgent, ChangeRiskAgent, CodeQualityAgent, DependencyAuditorAgent, ReleaseGatekeeperAgent,
    SecretScannerAgent, TestReliabilityAgent,
)
from app.agents.sre import ChangeCorrelationAgent, LogIntelligenceAgent, PostmortemWriterAgent, SLOAnalystAgent


def builtin_agents(instances: int | None = None) -> list[BaseAgent]:
    """Every built-in agent, ``instances`` times (default ``settings.AGENT_INSTANCES``, D-32).

    Instance 1 keeps the agent's own key; instance n is ``<key>-<n>``. Instances share the implementation but
    are separate registry entries with their own concurrency slots, health and attempt history, so selection
    can choose between them, learn which one succeeds, and fail over between them.
    """
    n = settings.AGENT_INSTANCES if instances is None else instances
    agents = []
    for cls in _BUILTIN:
        for i in range(1, n + 1):
            agent = cls()
            if i > 1:
                agent.id, agent.name = f"{agent.id}-{i}", f"{agent.name} (instance {i})"
            agents.append(agent)
    return agents


_BUILTIN: list[type[BaseAgent]] = [
        # data and incident analysis (Stages 4-8)
    DataAnalystAgent, DataQualityAgent, AnomalyDetectionAgent, StatisticalAnalysisAgent,
    VerificationAgent, RiskAnalysisAgent, ResearchAgent, ReportAgent, TextSummarizerAgent,
    # production reliability
    LogIntelligenceAgent, SLOAnalystAgent, ChangeCorrelationAgent, PostmortemWriterAgent,
    # release engineering
    ChangeRiskAgent, TestReliabilityAgent, DependencyAuditorAgent, SecretScannerAgent, CodeQualityAgent,
    APIContractGuardianAgent, ReleaseGatekeeperAgent,
    # engineering effectiveness, cost, capacity, compliance
    DoraMetricsAgent, FinOpsAgent, CapacityPlannerAgent, AccessReviewerAgent,
]
