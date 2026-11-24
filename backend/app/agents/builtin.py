"""The built-in agents loaded at startup (single source for the catalog). See docs/agents.md."""
from app.agents.base import BaseAgent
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


def builtin_agents() -> list[BaseAgent]:
    return [
        # data and incident analysis (Stages 4-8)
        DataAnalystAgent(), DataQualityAgent(), AnomalyDetectionAgent(), StatisticalAnalysisAgent(),
        VerificationAgent(), RiskAnalysisAgent(), ResearchAgent(), ReportAgent(), TextSummarizerAgent(),
        # production reliability
        LogIntelligenceAgent(), SLOAnalystAgent(), ChangeCorrelationAgent(), PostmortemWriterAgent(),
        # release engineering
        ChangeRiskAgent(), TestReliabilityAgent(), DependencyAuditorAgent(), SecretScannerAgent(), CodeQualityAgent(),
        APIContractGuardianAgent(), ReleaseGatekeeperAgent(),
        # engineering effectiveness, cost, capacity, compliance
        DoraMetricsAgent(), FinOpsAgent(), CapacityPlannerAgent(), AccessReviewerAgent(),
    ]
