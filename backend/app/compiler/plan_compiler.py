"""Graph-level validation of a ``PlanSpec`` before it is executed.

``PlanSpec`` already checks structure (unique keys, known dependencies, refs
listed in ``depends_on``). This module checks the graph: it must be acyclic.
Every plan — rule, manual or LLM — passes through ``compile_plan`` before a run
is created. Capability/eligibility checks happen per task at selection time,
so an unroutable task fails visibly instead of the whole plan being rejected.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.contracts.plan import PlanSpec
from app.core.errors import EAOSError, ErrorCode


@dataclass(frozen=True)
class CompiledPlan:
    plan: PlanSpec
    order: tuple[str, ...]  # one valid topological order
    dependents: dict[str, tuple[str, ...]]  # task -> tasks that directly depend on it

    def downstream(self, key: str) -> list[str]:
        """Every task that transitively depends on ``key``, in topological order."""
        seen: set[str] = set()
        stack = list(self.dependents.get(key, ()))
        while stack:
            k = stack.pop()
            if k not in seen:
                seen.add(k)
                stack.extend(self.dependents.get(k, ()))
        return [k for k in self.order if k in seen]


def compile_plan(plan: PlanSpec) -> CompiledPlan:
    deps = {t.key: list(t.depends_on) for t in plan.tasks}
    dependents: dict[str, list[str]] = {k: [] for k in deps}
    for key, upstream in deps.items():
        for u in upstream:
            dependents[u].append(key)

    # Kahn's algorithm, keeping plan order among ready tasks (deterministic).
    indegree = {k: len(v) for k, v in deps.items()}
    ready = [t.key for t in plan.tasks if indegree[t.key] == 0]
    order: list[str] = []
    while ready:
        key = ready.pop(0)
        order.append(key)
        for d in dependents[key]:
            indegree[d] -= 1
            if indegree[d] == 0:
                ready.append(d)

    if len(order) != len(deps):
        cyclic = sorted(k for k, n in indegree.items() if n > 0)
        raise EAOSError(ErrorCode.INVALID_PLAN, f"task graph contains a cycle involving {cyclic}")
    return CompiledPlan(plan, tuple(order), {k: tuple(v) for k, v in dependents.items()})
