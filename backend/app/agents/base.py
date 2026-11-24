"""Base class for in-process agents (v1 runtime).

An agent declares a contract (identity, capabilities, limits, permitted tools,
input/output JSON Schemas) and implements ``run(ctx) -> AgentResult``. It reads
inputs only from ``ctx.inputs`` / ``ctx.artifact(...)``, uses tools only through
``ctx.tools.call`` and models only through ``ctx.generate``. Performance figures
(reliability, latency) are never stored on the agent: they are derived from its
recorded attempts (D-13).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from app.contracts.agent import AgentContract, AgentResult, RetryPolicy
from app.contracts.enums import AgentStatus, RuntimeType


@dataclass(frozen=True)
class HealthReport:
    status: AgentStatus
    detail: dict[str, Any] = field(default_factory=dict)


class BaseAgent(ABC):
    def __init__(
        self,
        agent_id: str,
        name: str,
        description: str,
        capabilities: Sequence[str],
        *,
        version: str = "1.0.0",
        runtime_type: RuntimeType = RuntimeType.PYTHON,
        max_concurrency: int = 4,
        timeout_s: float = 60.0,
        retry_policy: RetryPolicy | None = None,
        permitted_tools: Sequence[str] = (),
        input_schema: dict[str, Any] | None = None,
        output_schema: dict[str, Any] | None = None,
        cost_hint: float = 0.0,
    ):
        self.id = agent_id
        self.name = name
        self.description = description
        self.capabilities = list(capabilities)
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
            agent_id=self.id, name=self.name, version=self.version, description=self.description,
            capabilities=tuple(self.capabilities), input_schema=self.input_schema, output_schema=self.output_schema,
            runtime_type=self.runtime_type, max_concurrency=self.max_concurrency, timeout_s=self.timeout_s,
            retry_policy=self.retry_policy, permitted_tools=self.permitted_tools, cost_hint=self.cost_hint,
        )

    async def health_check(self, available_tools: Sequence[str]) -> HealthReport:
        """Default check: every permitted tool must exist in the Tool Fabric.

        Agents with external dependencies (e.g. a model provider) override this.
        """
        missing = sorted(set(self.permitted_tools) - set(available_tools))
        if missing:
            return HealthReport(AgentStatus.OFFLINE, {"missing_tools": missing})
        return HealthReport(AgentStatus.ONLINE, {"tools": sorted(self.permitted_tools)})

    @abstractmethod
    async def run(self, ctx: Any) -> AgentResult:
        """Execute one attempt of a task. ``ctx`` is an ``app.runtime.context.TaskContext``."""
