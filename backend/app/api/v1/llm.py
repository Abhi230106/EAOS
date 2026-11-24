"""/api/v1/llm — model gateway health, a direct chat endpoint, and usage accounting."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import LLMUsageRow
from app.db.session import get_session
from app.llm.gateway import LLMGateway, get_llm_gateway

router = APIRouter(tags=["llm"])


class Message(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1)


class ChatRequest(BaseModel):
    messages: list[Message] = Field(min_length=1)
    provider: Literal["ollama", "cloud"] | None = None
    model: str | None = None
    json_mode: bool = False
    temperature: float = Field(default=0.2, ge=0, le=2)


class ChatOut(BaseModel):
    text: str
    parsed: dict[str, Any] | None
    provider: str
    model: str
    attempts: int
    tokens_in: int | None
    tokens_out: int | None
    cost_usd: float | None
    latency_ms: float
    findings_kind: Literal["model_generated"] = "model_generated"


@router.get("/llm/health")
async def llm_health(gateway: LLMGateway = Depends(get_llm_gateway)) -> dict:
    """Reachability of each configured provider; unconfigured providers say why."""
    return await gateway.health()


@router.post("/llm/chat", response_model=ChatOut)
async def llm_chat(body: ChatRequest, gateway: LLMGateway = Depends(get_llm_gateway)):
    result = await gateway.generate([m.model_dump() for m in body.messages], json_mode=body.json_mode,
                                    provider=body.provider, model=body.model, temperature=body.temperature,
                                    purpose="api_chat")
    return ChatOut(text=result.text, parsed=result.parsed, provider=result.provider, model=result.model,
                   attempts=result.attempts, tokens_in=result.tokens_in, tokens_out=result.tokens_out,
                   cost_usd=result.cost_usd, latency_ms=result.latency_ms)


@router.get("/llm/usage")
async def llm_usage(limit: int = Query(50, ge=1, le=500), session: AsyncSession = Depends(get_session)) -> dict:
    """Recorded provider calls (newest first) and totals per provider/model."""
    rows = (await session.execute(select(LLMUsageRow).order_by(LLMUsageRow.created_at.desc()).limit(limit))).scalars()
    totals = (await session.execute(
        select(LLMUsageRow.provider, LLMUsageRow.model, func.count(),
               func.count().filter(LLMUsageRow.succeeded.is_(False)),
               func.sum(LLMUsageRow.tokens_in), func.sum(LLMUsageRow.tokens_out), func.sum(LLMUsageRow.cost_usd),
               func.avg(LLMUsageRow.latency_ms))
        .group_by(LLMUsageRow.provider, LLMUsageRow.model))).all()
    return {
        "totals": [{"provider": p, "model": m, "calls": n, "failed": f, "tokens_in": ti, "tokens_out": to,
                    "cost_usd": float(c) if c is not None else None,
                    "avg_latency_ms": round(lat, 3) if lat is not None else None}
                   for p, m, n, f, ti, to, c, lat in totals],
        "recent": [{"id": str(r.id), "run_id": str(r.run_id) if r.run_id else None, "provider": r.provider,
                    "model": r.model, "purpose": r.purpose, "tokens_in": r.tokens_in, "tokens_out": r.tokens_out,
                    "cost_usd": float(r.cost_usd) if r.cost_usd is not None else None, "latency_ms": r.latency_ms,
                    "succeeded": r.succeeded, "error": r.error, "created_at": r.created_at.isoformat()}
                   for r in rows],
    }
