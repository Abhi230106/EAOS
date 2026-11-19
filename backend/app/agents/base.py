from abc import ABC, abstractmethod
from typing import List, Dict, Any
from app.contracts.workflow import Agent as AgentModel, Task

class BaseAgent(ABC):
    def __init__(
        self,
        agent_id: str,
        name: str,
        description: str,
        capabilities: List[str],
        reliability: float = 0.95,
        availability: float = 1.0,
        performance: float = 0.92,
        status: str = "ONLINE",
        execution_count: int = 0
    ):
        self.id = agent_id
        self.name = name
        self.description = description
        self.capabilities = capabilities
        self.reliability = reliability
        self.availability = availability
        self.performance = performance
        self.status = status
        self.execution_count = execution_count

    def increment_execution(self):
        self.execution_count += 1

    def set_busy(self):
        self.status = "BUSY"
        self.availability = 0.20

    def set_online(self):
        self.status = "ONLINE"
        self.availability = 1.00

    def record_execution_result(self, success: bool, execution_time_sec: float):
        self.execution_count += 1
        # Exponentially Weighted Moving Average (EWMA) for dynamic Reliability & Performance metrics
        alpha = 0.05  # Learning rate / smooth adaptation factor
        target_rel = 1.0 if success else 0.0
        self.reliability = round(max(0.5, min(1.0, (1 - alpha) * self.reliability + alpha * target_rel)), 3)

        # Latency-based performance score (faster execution -> higher performance score)
        latency_score = max(0.60, min(1.0, 1.1 - (execution_time_sec / 3.0)))
        self.performance = round(max(0.5, min(1.0, (1 - alpha) * self.performance + alpha * latency_score)), 3)

    def to_model(self) -> AgentModel:
        return AgentModel(
            id=self.id,
            name=self.name,
            description=self.description,
            capabilities=self.capabilities,
            reliability=self.reliability,
            availability=self.availability,
            performance=self.performance,
            status=self.status,
            execution_count=self.execution_count
        )

    @abstractmethod
    async def execute(
        self,
        task: Task,
        context: Any,
        tracer: Any,
        tool_fabric: Any
    ) -> Dict[str, Any]:
        """
        Execute the assigned task using available tools and context.
        Must return a structured dictionary output.
        """
        pass
