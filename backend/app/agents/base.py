from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from app.contracts.agent import AgentContract, AgentResult, RetryPolicy
from app.contracts.enums import AgentStatus, RuntimeType
from app.contracts.workflow import Agent as AgentModel, Task


@dataclass(frozen=True)
class HealthReport:
    status: AgentStatus
    detail: Dict[str, Any] = field(default_factory=dict)


class BaseAgent(ABC):
    """Base class for in-process agents.

    Contract fields (version, runtime type, limits, tools, schemas) describe the
    agent to the registry and selector; see ``contract``. The legacy
    reliability/availability/performance floats are still used by the legacy
    scorer and will be replaced by history-derived metrics in Stage 5 (D-13).
    """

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
        execution_count: int = 0,
        *,
        version: str = "1.0.0",
        runtime_type: RuntimeType = RuntimeType.PYTHON,
        max_concurrency: int = 4,
        timeout_s: float = 60.0,
        retry_policy: Optional[RetryPolicy] = None,
        permitted_tools: Sequence[str] = (),
        input_schema: Optional[Dict[str, Any]] = None,
        output_schema: Optional[Dict[str, Any]] = None,
        cost_hint: float = 0.0,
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

        self.version = version
        self.runtime_type = runtime_type
        self.max_concurrency = max_concurrency
        self.timeout_s = timeout_s
        self.retry_policy = retry_policy or RetryPolicy()
        self.permitted_tools = tuple(permitted_tools)
        self.input_schema = input_schema or {"type": "object"}
        self.output_schema = output_schema or {"type": "object"}
        self.cost_hint = cost_hint

    @property
    def contract(self) -> AgentContract:
        """The agent's declared contract (validated; raises if the declaration is invalid)."""
        return AgentContract(
            agent_id=self.id,
            name=self.name,
            version=self.version,
            description=self.description,
            capabilities=tuple(self.capabilities),
            input_schema=self.input_schema,
            output_schema=self.output_schema,
            runtime_type=self.runtime_type,
            max_concurrency=self.max_concurrency,
            timeout_s=self.timeout_s,
            retry_policy=self.retry_policy,
            permitted_tools=self.permitted_tools,
            cost_hint=self.cost_hint,
        )

    async def health_check(self, available_tools: Sequence[str]) -> HealthReport:
        """Default check: every permitted tool must be available in the Tool Fabric.

        Agents with external dependencies (e.g. an LLM provider) override this.
        """
        missing = sorted(set(self.permitted_tools) - set(available_tools))
        if missing:
            return HealthReport(AgentStatus.OFFLINE, {"missing_tools": missing})
        return HealthReport(AgentStatus.ONLINE, {"tools": sorted(self.permitted_tools)})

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

    # ------------------------------------------------------------ v1 runtime
    @property
    def supports_task_context(self) -> bool:
        """True if this agent implements ``run`` (the v1 interface the run manager calls).

        Legacy agents only implement ``execute`` (SharedContext + magic keys) and
        are rejected by v1 selection with a stated reason until ported (Stage 8).
        """
        return type(self).run is not BaseAgent.run

    async def run(self, ctx: Any) -> AgentResult:
        """Execute one attempt of a task. ``ctx`` is an ``app.runtime.context.TaskContext``."""
        raise NotImplementedError(f"{type(self).__name__} has not been ported to the v1 task-context interface")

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
