"""What an agent sees while executing one task attempt (D-06).

Agents receive only their resolved inputs, the run's dataset (if any) and the
tools their contract permits. They never read other tasks' outputs directly:
upstream values arrive through declared ``InputRef`` inputs.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from app.core.errors import EAOSError, ErrorCode


class ScopedTools:
    """Tool Fabric view restricted to an agent's ``permitted_tools``."""

    def __init__(self, fabric: Any, permitted: tuple[str, ...]):
        self._fabric = fabric
        self._permitted = frozenset(permitted)
        self.calls: list[dict[str, str]] = []

    def call(self, tool: str, method: str, **kwargs: Any) -> Any:
        if tool not in self._permitted:
            raise EAOSError(ErrorCode.TOOL_NOT_PERMITTED, f"tool '{tool}' is not in this agent's permitted_tools",
                            retryable=False)
        self.calls.append({"tool": tool, "method": method})
        return self._fabric.execute_tool(tool, method, **kwargs)


@dataclass
class TaskContext:
    run_id: uuid.UUID
    task_key: str
    title: str
    description: str
    attempt_no: int
    inputs: dict[str, Any]
    tools: ScopedTools
    dataset_csv: str | None = None
    artifacts: dict[str, str] = field(default_factory=dict)  # named run inputs (logs, specs, reports, code)
    task_id: uuid.UUID | None = None
    objective: str = ""
    # inputs whose (optional) upstream did not succeed: name -> reason. Agents must say what they lacked.
    unavailable_inputs: dict[str, str] = field(default_factory=dict)
    llm: Any = None  # model gateway (app.llm.gateway.LLMGateway); use ``generate``
    events: list[dict[str, Any]] = field(default_factory=list)

    async def generate(self, messages: list[dict[str, str]], *, purpose: str, **kwargs: Any) -> Any:
        """Call the model gateway with this run/task attached to the usage rows."""
        if self.llm is None:
            raise EAOSError(ErrorCode.PROVIDER_UNAVAILABLE, "no model gateway available", retryable=False)
        return await self.llm.generate(messages, purpose=purpose, run_id=self.run_id, run_task_id=self.task_id,
                                       **kwargs)

    def artifact(self, name: str) -> str:
        """Text of the named run artifact. Fails clearly (non-retryable) if the run does not have it."""
        if name in self.artifacts:
            return self.artifacts[name]
        available = sorted(self.artifacts) + (["dataset (primary)"] if self.dataset_csv else [])
        raise EAOSError(ErrorCode.INVALID_INPUT, f"artifact '{name}' was not provided with this run "
                        f"(available: {available or 'none'})", retryable=False)

    def source(self, default_name: str, input_name: str = "source") -> tuple[str, str]:
        """Resolve an agent's main input: the artifact named by input ``source`` (or ``default_name``);
        if the run has no such artifact but has a primary dataset and no named artifacts, use the dataset.
        Returns (name, text)."""
        name = self.inputs.get(input_name) or default_name
        if name in self.artifacts:
            return name, self.artifacts[name]
        if not self.artifacts and self.dataset_csv and not self.inputs.get(input_name):
            return "dataset", self.dataset_csv
        return name, self.artifact(name)

    def emit(self, message: str, **payload: Any) -> None:
        """Record a progress note; persisted as an AGENT_EVENT after the attempt finishes."""
        self.events.append({"message": message, "payload": payload or None})


def resolve_path(output: dict[str, Any] | None, path: str) -> Any:
    """Follow ``a.b.c`` into an upstream output. Raises KeyError if any segment is missing."""
    value: Any = output
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            raise KeyError(path)
        value = value[part]
    return value
