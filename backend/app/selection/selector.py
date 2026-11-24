"""Two-stage agent selection (architecture §3).

Stage 1 — eligibility (hard filter). An agent is eligible only if it declares
*every* required capability, is enabled, is not OFFLINE, and has an implementation
loaded in this process. Every agent
that declares the capabilities but fails a rule is listed in ``rejected`` with
the reason. No eligible agent -> the task fails with NO_ELIGIBLE_AGENT; it is
never routed to an unrelated agent.

Stage 2 — ranking. ``score = Σ wᵢ·fᵢ`` with every feature in [0, 1]:

* ``capability``   specialisation: required / declared capabilities (an agent
                   built for exactly this job beats a generalist that also has it)
* ``reliability``  Beta-prior success rate from the agent's attempt history
* ``availability`` free share of the agent's concurrency slots right now
                   (halved while the agent is DEGRADED)
* ``performance``  median latency relative to the other candidates:
                   ref / (ref + p50), ref = median p50 of candidates with
                   history; 0.5 (neutral) when the agent has no latency history

Ties: lower ``cost_hint``, then ``agent_key``. The whole computation — weights,
features, contributions and raw evidence — is returned for persistence.

Strategies (D-32). ``greedy`` uses the posterior *mean* reliability, so it always
picks the best-looking agent and never tries one it ranks lower: it cannot learn
that an untried instance is better. ``thompson`` (default) uses one *sample* from
each agent's Beta(successes + alpha, failures + beta) posterior: an agent with
little history is sometimes ranked first and gets tried, an agent with a long
record of failures almost never is. Both the mean and the sample are recorded.
"""
from __future__ import annotations

import random
import statistics
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import BaseAgent
from app.contracts.enums import AgentStatus
from app.compiler.plan_compiler import AgentView, CapabilityView
from app.contracts.selection import SelectionWeights
from app.core.config import settings
from app.db.models import AgentCapabilityRow, AgentRow
from app.registry.catalog import AgentCatalog
from app.selection.metrics import AgentMetrics, agent_metrics

STRATEGIES = {"greedy": "weighted_v1", "thompson": "weighted_thompson_v1"}
STRATEGY = STRATEGIES["greedy"]
_default_rng = random.Random()
NEUTRAL = 0.5


@dataclass
class Selection:
    agent: BaseAgent | None
    row: AgentRow | None
    weights: dict[str, Any]
    ranked: list[dict[str, Any]] = field(default_factory=list)
    rejected: list[dict[str, Any]] = field(default_factory=list)

    @property
    def chosen_key(self) -> str | None:
        return self.row.agent_key if self.row else None


def _rejection(row: AgentRow, catalog: AgentCatalog) -> str | None:
    if not row.enabled:
        return "disabled"
    if row.status == AgentStatus.OFFLINE:
        return "offline"
    if catalog.get(row.agent_key) is None:
        return "no implementation loaded in this process"
    return None


def rank(candidates: list[tuple[AgentRow, AgentMetrics, int]], required: list[str],
         weights: SelectionWeights, *, strategy: str = "greedy",
         rng: random.Random | None = None) -> list[dict[str, Any]]:
    """Score eligible candidates. Pure function of its inputs and, for ``thompson``, the random draws."""
    rng = rng or _default_rng
    known = [m.p50_ms for _, m, _ in candidates if m.p50_ms is not None]
    ref = statistics.median(known) if known else None
    scored = []
    for row, m, in_flight in candidates:
        declared = sorted(c.capability for c in row.capabilities)
        capability = len(set(required)) / len(declared) if declared else 0.0
        availability = max(0.0, 1.0 - in_flight / row.max_concurrency)
        if row.status == AgentStatus.DEGRADED:
            availability *= 0.5
        if m.p50_ms is None or ref is None:
            performance = NEUTRAL
        else:
            performance = ref / (ref + m.p50_ms) if (ref + m.p50_ms) > 0 else NEUTRAL
        reliability = m.reliability
        if strategy == "thompson":
            a, b = m.prior
            reliability = rng.betavariate(m.successes + a, (m.samples - m.successes) + b)
        features = {"capability": capability, "reliability": reliability,
                    "availability": availability, "performance": performance}
        contributions = {k: getattr(weights, k) * v for k, v in features.items()}
        scored.append({
            "agent_key": row.agent_key,
            "score": round(sum(contributions.values()), 6),
            "features": {k: round(v, 6) for k, v in features.items()},
            "contributions": {k: round(v, 6) for k, v in contributions.items()},
            "evidence": {
                **m.as_dict(),
                "in_flight": in_flight,
                "max_concurrency": row.max_concurrency,
                "status": row.status.value,
                "declared_capabilities": declared,
                "latency_reference_ms": ref,
                "latency_history": m.p50_ms is not None,
                "reliability_mean": m.reliability,
                "reliability_used": "posterior sample" if strategy == "thompson" else "posterior mean",
            },
            "cost_hint": row.cost_hint,
        })
    scored.sort(key=lambda c: (-c["score"], c["cost_hint"], c["agent_key"]))
    for i, c in enumerate(scored):
        c["rank"] = i + 1
    return scored


async def select_agent(session: AsyncSession, catalog: AgentCatalog, capabilities: list[str], *,
                       weights: SelectionWeights | None = None,
                       in_flight: Callable[[str], int] = lambda _key: 0, strategy: str | None = None,
                       rng: random.Random | None = None, exclude: set[str] | frozenset[str] = frozenset(),
                       ) -> Selection:
    """``exclude``: instances that already failed this task (failover); they are listed as rejected."""
    weights = weights or SelectionWeights.from_settings()
    strategy = strategy or settings.SELECTION_STRATEGY
    caps = sorted(set(capabilities))
    stmt = (select(AgentRow).join(AgentCapabilityRow)
            .where(AgentCapabilityRow.capability.in_(caps))
            .group_by(AgentRow.id)
            .having(func.count(AgentCapabilityRow.capability) == len(caps)))
    rows = (await session.execute(stmt)).scalars().all()

    eligible: list[AgentRow] = []
    rejected: list[dict[str, Any]] = []
    for row in rows:
        reason = "already failed this task (failover)" if row.agent_key in exclude else _rejection(row, catalog)
        if reason:
            rejected.append({"agent_key": row.agent_key, "reason": reason})
        else:
            eligible.append(row)
    rejected.sort(key=lambda r: r["agent_key"])

    metrics = await agent_metrics(session, [r.id for r in eligible])
    ranked = rank([(r, metrics[r.id], in_flight(r.agent_key)) for r in eligible], caps, weights,
                  strategy=strategy, rng=rng)
    record = {**weights.model_dump(), "strategy": STRATEGIES[strategy], "required_capabilities": caps,
              "history_window": settings.SELECTION_HISTORY_WINDOW,
              "prior": {"alpha": settings.SELECTION_PRIOR_ALPHA, "beta": settings.SELECTION_PRIOR_BETA}}
    if not ranked:
        return Selection(None, None, record, ranked, rejected)
    chosen = next(r for r in eligible if r.agent_key == ranked[0]["agent_key"])
    return Selection(catalog.get(chosen.agent_key), chosen, record, ranked, rejected)


async def capability_view(session: AsyncSession, catalog: AgentCatalog) -> CapabilityView:
    """Registry snapshot used by the plan compiler and the LLM planner prompt."""
    rows = (await session.execute(select(AgentRow).order_by(AgentRow.agent_key))).scalars().all()
    agents = []
    for row in rows:
        contract = row.contract or {}
        agents.append(AgentView(agent_key=row.agent_key, description=row.description,
                                capabilities=frozenset(c.capability for c in row.capabilities),
                                runnable=_rejection(row, catalog) is None,
                                output_schema=contract.get("output_schema"),
                                input_schema=contract.get("input_schema")))
    return CapabilityView(tuple(agents))
