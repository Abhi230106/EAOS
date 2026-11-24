"""/api/v1 agent registry, capability index and discovery (DB-backed)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.schemas import (
    AgentHealthOut, AgentOut, AgentPatch, CapabilityOut, DiscoveryOut, FaultIn, HealthCheckOut,
)
from app.contracts.agent import AgentContract
from app.core.errors import EAOSError, ErrorCode
from app.db.models import AgentCapabilityRow, AgentHealthCheckRow, AgentRow
from app.db.repositories import AgentRepository
from app.db.session import get_session
from app.core.logging import get_logger
from app.registry.catalog import agent_catalog
from app.runtime.faults import fault_injector

logger = get_logger(__name__)

router = APIRouter(tags=["agents"])


@router.get("/agents", response_model=list[AgentOut])
async def list_agents(enabled_only: bool = False, session: AsyncSession = Depends(get_session)):
    rows = await AgentRepository(session).list(enabled_only=enabled_only)
    return [AgentOut.from_row(r, agent_catalog) for r in rows]


@router.post("/agents", response_model=AgentOut, status_code=status.HTTP_201_CREATED)
async def register_agent(contract: AgentContract, session: AsyncSession = Depends(get_session)):
    """Register an agent declaration. Without a loaded implementation it is stored as not executable."""
    row = await agent_catalog.register_contract(session, contract)
    await session.commit()
    await session.refresh(row)
    return AgentOut.from_row(row, agent_catalog)


@router.get("/agents/{agent_key}", response_model=AgentOut)
async def get_agent(agent_key: str, session: AsyncSession = Depends(get_session)):
    return AgentOut.from_row(await AgentRepository(session).require(agent_key), agent_catalog)


@router.put("/agents/{agent_key}", response_model=AgentOut)
async def update_agent(agent_key: str, contract: AgentContract, session: AsyncSession = Depends(get_session)):
    if contract.agent_id != agent_key:
        raise EAOSError(ErrorCode.INVALID_INPUT, "agent_id in the body must match the URL")
    row = await agent_catalog.update_contract(session, contract)
    await session.commit()
    await session.refresh(row)
    return AgentOut.from_row(row, agent_catalog)


@router.patch("/agents/{agent_key}", response_model=AgentOut)
async def patch_agent(agent_key: str, patch: AgentPatch, session: AsyncSession = Depends(get_session)):
    row = await AgentRepository(session).require(agent_key)
    row.enabled = patch.enabled
    await session.commit()
    await session.refresh(row)
    return AgentOut.from_row(row, agent_catalog)


@router.delete("/agents/{agent_key}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_agent(agent_key: str, session: AsyncSession = Depends(get_session)):
    await agent_catalog.unregister(session, agent_key)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/agents/{agent_key}/health", response_model=AgentHealthOut)
async def get_agent_health(agent_key: str, limit: int = Query(10, ge=1, le=100),
                           session: AsyncSession = Depends(get_session)):
    row = await AgentRepository(session).require(agent_key)
    checks = (await session.execute(
        select(AgentHealthCheckRow).where(AgentHealthCheckRow.agent_id == row.id)
        .order_by(AgentHealthCheckRow.checked_at.desc(), AgentHealthCheckRow.id).limit(limit)
    )).scalars().all()
    return AgentHealthOut(agent_key=row.agent_key, status=row.status,
                          executable=agent_catalog.is_executable(row.agent_key),
                          last_heartbeat_at=row.last_heartbeat_at,
                          recent_checks=[HealthCheckOut.from_row(c) for c in checks])


@router.post("/agents/{agent_key}/health-check", response_model=HealthCheckOut)
async def run_health_check(agent_key: str, session: AsyncSession = Depends(get_session)):
    check = await agent_catalog.check_health(session, agent_key)
    await session.commit()
    await session.refresh(check)
    return HealthCheckOut.from_row(check)


@router.get("/capabilities", response_model=list[CapabilityOut])
async def list_capabilities(session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(
        select(AgentCapabilityRow.capability, AgentRow.agent_key)
        .join(AgentRow, AgentRow.id == AgentCapabilityRow.agent_id)
        .order_by(AgentCapabilityRow.capability, AgentRow.agent_key)
    )).all()
    index: dict[str, list[str]] = {}
    for capability, agent_key in rows:
        index.setdefault(capability, []).append(agent_key)
    return [CapabilityOut(capability=c, agents=a) for c, a in index.items()]


@router.get("/discovery", response_model=DiscoveryOut)
async def discover(capabilities: str = Query(..., description="Comma-separated, e.g. anomaly_detection,statistics"),
                   session: AsyncSession = Depends(get_session)):
    required = sorted({c.strip() for c in capabilities.split(",") if c.strip()})
    if not required:
        raise EAOSError(ErrorCode.INVALID_INPUT, "at least one capability is required")
    rows = await agent_catalog.discover(session, required)
    return DiscoveryOut(required_capabilities=required, candidates=[AgentOut.from_row(r, agent_catalog) for r in rows])


# ------------------------------------------------------------------ fault injection (D-32)
@router.get("/faults")
async def list_faults() -> dict:
    """Active simulated faults by agent instance. Injected failures are labelled in attempts and events."""
    return {key: spec.as_dict() for key, spec in sorted(fault_injector.all().items())}


@router.put("/agents/{agent_key}/fault", response_model=AgentOut)
async def set_fault(agent_key: str, body: FaultIn, request: Request, session: AsyncSession = Depends(get_session)):
    """Degrade one agent instance on purpose (failure rate and/or added latency) to test routing and failover."""
    row = await AgentRepository(session).require(agent_key)
    principal = getattr(request.state, "principal", None)
    spec = fault_injector.set(agent_key, failure_rate=body.failure_rate, latency_ms=body.latency_ms,
                              set_by=principal.name if principal else None)
    logger.warning("fault injection changed", extra={"agent": agent_key, **spec.as_dict()})
    return AgentOut.from_row(row, agent_catalog)


@router.delete("/agents/{agent_key}/fault", response_model=AgentOut)
async def clear_fault(agent_key: str, session: AsyncSession = Depends(get_session)):
    row = await AgentRepository(session).require(agent_key)
    fault_injector.clear(agent_key)
    logger.warning("fault injection cleared", extra={"agent": agent_key})
    return AgentOut.from_row(row, agent_catalog)
