"""Agent selection for the v1 runtime — Stage 4: eligibility only.

Stage 5 replaces the ranking step with weighted, history-derived scoring. What
is already final here is the *eligibility* stage and its audit trail: every
agent declaring the required capabilities is either ranked or rejected with a
reason, and the decision is persisted. If nothing is eligible, the task fails
with NO_ELIGIBLE_AGENT — it is never routed to an unrelated agent.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import BaseAgent
from app.contracts.enums import AgentStatus
from app.db.models import AgentCapabilityRow, AgentRow
from app.registry.catalog import AgentCatalog

SELECTION_STRATEGY = {
    "strategy": "eligibility_only",
    "order": "cost_hint asc, agent_key asc",
    "note": "Stage 4 placeholder ranking; weighted scoring arrives in Stage 5",
}


@dataclass
class Selection:
    agent: BaseAgent | None
    row: AgentRow | None
    ranked: list[dict[str, Any]] = field(default_factory=list)
    rejected: list[dict[str, Any]] = field(default_factory=list)


def _rejection(row: AgentRow, catalog: AgentCatalog) -> str | None:
    if not row.enabled:
        return "disabled"
    if row.status == AgentStatus.OFFLINE:
        return "offline"
    impl = catalog.get(row.agent_key)
    if impl is None:
        return "no implementation loaded in this process"
    if not impl.supports_task_context:
        return "not ported to the v1 task-context interface"
    return None


async def select_agent(session: AsyncSession, catalog: AgentCatalog, capabilities: list[str]) -> Selection:
    caps = sorted(set(capabilities))
    # every agent (enabled or not) declaring all required capabilities
    stmt = (select(AgentRow).join(AgentCapabilityRow)
            .where(AgentCapabilityRow.capability.in_(caps))
            .group_by(AgentRow.id)
            .having(func.count(AgentCapabilityRow.capability) == len(caps)))
    rows = (await session.execute(stmt)).scalars().all()

    eligible: list[AgentRow] = []
    rejected: list[dict[str, Any]] = []
    for row in rows:
        reason = _rejection(row, catalog)
        if reason:
            rejected.append({"agent_key": row.agent_key, "reason": reason})
        else:
            eligible.append(row)
    eligible.sort(key=lambda r: (r.cost_hint, r.agent_key))
    ranked = [{"agent_key": r.agent_key, "rank": i + 1, "status": r.status.value, "cost_hint": r.cost_hint}
              for i, r in enumerate(eligible)]
    rejected.sort(key=lambda r: r["agent_key"])
    if not eligible:
        return Selection(None, None, ranked, rejected)
    chosen = eligible[0]
    return Selection(catalog.get(chosen.agent_key), chosen, ranked, rejected)
