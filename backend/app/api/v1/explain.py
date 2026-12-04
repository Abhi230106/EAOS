"""/api/v1/explain: plain-language explanation of any dashboard page (D-35). Model-generated, labelled, checked."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.llm.gateway import LLMGateway, get_llm_gateway
from app.reporting.explain import explain_page

router = APIRouter(tags=["explain"])


class ExplainRequest(BaseModel):
    topic: str = Field(description="which page: overview, plan, routing, agent, observability, context, agents")
    facts: Any = Field(description="the figures the page shows, as returned by the API")


@router.post("/explain")
async def explain(body: ExplainRequest, gateway: LLMGateway = Depends(get_llm_gateway)) -> dict:
    """Ask the local model to explain a page's figures for a non-engineer (5-30 s). Nothing is stored."""
    return await explain_page(body.topic, body.facts, gateway)
