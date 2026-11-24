"""Graph-level validation of a ``PlanSpec`` before it is executed.

``PlanSpec`` already checks structure (unique keys, known dependencies, refs
listed in ``depends_on``). This module checks the graph: it must be acyclic.
Every plan — rule, manual or LLM — passes through ``compile_plan`` before a run
is created. Capability/eligibility checks happen per task at selection time,
so an unroutable task fails visibly instead of the whole plan being rejected.
"""
from __future__ import annotations

import json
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


# ---------------------------------------------------------------------------
# Semantic checks against the registry (Stage 7)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AgentView:
    agent_key: str
    description: str
    capabilities: frozenset[str]
    runnable: bool  # passes selection eligibility right now
    output_schema: dict | None = None
    input_schema: dict | None = None

    @property
    def output_fields(self) -> frozenset[str] | None:
        """Top-level output fields, or None when the schema declares none."""
        props = (self.output_schema or {}).get("properties")
        return frozenset(props) if isinstance(props, dict) else None

    @property
    def input_fields(self) -> frozenset[str] | None:
        props = (self.input_schema or {}).get("properties")
        return frozenset(props) if isinstance(props, dict) else None


def _path_status(schema: dict | None, parts: list[str]) -> str:
    """'ok' if every segment is a declared property; 'missing' if a declared level lacks it;
    'unverifiable' if some level declares no properties."""
    node = schema or {}
    for part in parts:
        props = node.get("properties")
        if not isinstance(props, dict):
            return "unverifiable"
        if part not in props:
            return "missing"
        node = props[part]
    return "ok"


@dataclass(frozen=True)
class CapabilityView:
    agents: tuple[AgentView, ...]

    @property
    def declared(self) -> set[str]:
        return {c for a in self.agents for c in a.capabilities}

    def runnable_for(self, capabilities) -> list[AgentView]:
        need = set(capabilities)
        return [a for a in self.agents if a.runnable and need <= a.capabilities]

    @property
    def runnable_agents(self) -> list[AgentView]:
        return [a for a in self.agents if a.runnable]


def check_plan(plan: PlanSpec, view: CapabilityView) -> list[str]:
    """Every problem that would stop this plan from running as written (empty list = OK)."""
    issues: list[str] = []
    try:
        compile_plan(plan)
    except EAOSError as exc:
        issues.append(exc.message)
    declared = view.declared
    for task in plan.tasks:
        unknown = sorted(set(task.required_capabilities) - declared)
        if unknown:
            issues.append(f"task '{task.key}': unknown capability {unknown}; no registered agent declares it")
        elif not view.runnable_for(task.required_capabilities):
            issues.append(f"task '{task.key}': no runnable agent has all of {sorted(task.required_capabilities)}")
    # Redundancy: same candidate agents + same inputs (+ the same run dataset) = the same output.
    seen: dict[tuple, str] = {}
    for task in plan.tasks:
        agents = tuple(sorted(a.agent_key for a in view.runnable_for(task.required_capabilities)))
        if not agents:
            continue
        signature = (agents, json.dumps({k: (v.model_dump() if hasattr(v, "model_dump") else v)
                                         for k, v in task.inputs.items()}, sort_keys=True, default=str))
        if signature in seen:
            issues.append(f"task '{task.key}' repeats task '{seen[signature]}': same agent(s) {list(agents)} "
                          "and same inputs, so it would produce the same output; merge them")
        else:
            seen[signature] = task.key

    by_key = {t.key: t for t in plan.tasks}
    for task in plan.tasks:
        consumers = view.runnable_for(task.required_capabilities)
        accepted = [c.input_fields for c in consumers]
        for name, value in task.inputs.items():
            if consumers and all(f is not None for f in accepted) and not any(name in f for f in accepted):
                known = sorted({x for f in accepted for x in (f or ())})
                issues.append(f"task '{task.key}': input '{name}' is not accepted by its agent (accepts {known})")
            ref = getattr(value, "ref", None)
            if ref is None or value.task_key not in by_key:
                continue
            producers = view.runnable_for(by_key[value.task_key].required_capabilities)
            if not producers:
                continue  # already reported as unroutable
            statuses = {_path_status(p.output_schema, ref.split(".")[1:]) for p in producers}
            if "ok" in statuses:
                continue
            known = sorted({f for p in producers for f in (p.output_fields or ())})
            if statuses == {"missing"}:
                issues.append(f"task '{task.key}': input '{name}' refers to '{ref}', but agents for "
                              f"'{value.task_key}' do not output it (top-level outputs: {known})")
            else:
                issues.append(f"task '{task.key}': input '{name}' refers to '{ref}', which cannot be verified "
                              f"against the declared output schema; reference a declared field ({known})")
    return issues


def validate_plan(plan: PlanSpec, view: CapabilityView) -> CompiledPlan:
    """Strict compile: raise INVALID_PLAN listing every issue."""
    issues = check_plan(plan, view)
    if issues:
        raise EAOSError(ErrorCode.INVALID_PLAN, "; ".join(issues))
    return compile_plan(plan)
