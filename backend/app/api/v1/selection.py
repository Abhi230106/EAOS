"""/api/v1 routing preview and history-derived agent metrics."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.selection import SelectionWeights
from app.db.repositories import AgentRepository
from app.db.session import get_session
from app.registry.catalog import agent_catalog
from app.runtime.run_manager import run_manager
from app.selection.metrics import agent_metrics
from app.selection.selector import select_agent

router = APIRouter(tags=["selection"])


class PreviewRequest(BaseModel):
    required_capabilities: list[str] = Field(min_length=1)
    weights: SelectionWeights | None = None
    strategy: Literal["greedy", "thompson"] | None = None  # default: SELECTION_STRATEGY


class PreviewOut(BaseModel):
    chosen: str | None
    weights: dict
    ranked: list[dict]
    rejected: list[dict]


@router.post("/selection/preview", response_model=PreviewOut)
async def preview(body: PreviewRequest, session: AsyncSession = Depends(get_session)):
    """Run both selection stages now, without executing or persisting anything."""
    sel = await select_agent(session, agent_catalog, body.required_capabilities,
                             weights=body.weights, in_flight=run_manager.in_flight, strategy=body.strategy)
    return PreviewOut(chosen=sel.chosen_key, weights=sel.weights, ranked=sel.ranked, rejected=sel.rejected)


@router.get("/agents/{agent_key}/metrics")
async def metrics(agent_key: str, session: AsyncSession = Depends(get_session)) -> dict:
    """Reliability and latency computed from this agent's attempt history (D-13)."""
    row = await AgentRepository(session).require(agent_key)
    m = (await agent_metrics(session, [row.id]))[row.id]
    return {"agent_key": agent_key, **m.as_dict(), "in_flight": run_manager.in_flight(agent_key)}
