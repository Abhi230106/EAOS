"""Persistence for the agent registry. Methods flush; the caller owns the transaction."""
from __future__ import annotations

from collections.abc import Iterable, Sequence

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.agent import AgentContract
from app.contracts.enums import AgentStatus
from app.core.errors import EAOSError, ErrorCode
from app.db.models import AgentCapabilityRow, AgentHealthCheckRow, AgentRow


class AgentRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def upsert_from_contract(self, contract: AgentContract) -> AgentRow:
        """Create the agent, or update it in place if ``agent_key`` already exists."""
        row = await self.get_by_key(contract.agent_id)
        if row is None:
            row = AgentRow(agent_key=contract.agent_id)
            self.session.add(row)
        row.name = contract.name
        row.version = contract.version
        row.description = contract.description
        row.runtime_type = contract.runtime_type
        row.max_concurrency = contract.max_concurrency
        row.timeout_s = contract.timeout_s
        row.cost_hint = contract.cost_hint
        row.contract = contract.model_dump(mode="json")
        if row.status is None:
            row.status = AgentStatus.ONLINE
        if row.enabled is None:
            row.enabled = True

        wanted = set(contract.capabilities)
        current = {c.capability for c in row.capabilities}
        row.capabilities = [c for c in row.capabilities if c.capability in wanted] + [
            AgentCapabilityRow(capability=cap) for cap in sorted(wanted - current)
        ]
        await self.session.flush()
        return row

    async def get_by_key(self, agent_key: str) -> AgentRow | None:
        result = await self.session.execute(select(AgentRow).where(AgentRow.agent_key == agent_key))
        return result.scalar_one_or_none()

    async def require(self, agent_key: str) -> AgentRow:
        row = await self.get_by_key(agent_key)
        if row is None:
            raise EAOSError(ErrorCode.NOT_FOUND, f"agent '{agent_key}' is not registered")
        return row

    async def list(self, *, enabled_only: bool = False) -> Sequence[AgentRow]:
        stmt = select(AgentRow).order_by(AgentRow.agent_key)
        if enabled_only:
            stmt = stmt.where(AgentRow.enabled.is_(True))
        return (await self.session.execute(stmt)).scalars().all()

    async def find_with_all_capabilities(self, capabilities: Iterable[str]) -> Sequence[AgentRow]:
        """Agents declaring every requested capability (the capability part of eligibility)."""
        caps = sorted(set(capabilities))
        if not caps:
            return await self.list(enabled_only=True)
        matching_ids = (
            select(AgentCapabilityRow.agent_id)
            .where(AgentCapabilityRow.capability.in_(caps))
            .group_by(AgentCapabilityRow.agent_id)
            .having(func.count() == len(caps))
        )
        stmt = (
            select(AgentRow)
            .where(AgentRow.id.in_(matching_ids), AgentRow.enabled.is_(True))
            .order_by(AgentRow.agent_key)
        )
        return (await self.session.execute(stmt)).scalars().all()

    async def all_capabilities(self) -> list[str]:
        stmt = select(AgentCapabilityRow.capability).distinct().order_by(AgentCapabilityRow.capability)
        return list((await self.session.execute(stmt)).scalars().all())

    async def set_status(self, agent_key: str, status: AgentStatus) -> AgentRow:
        row = await self.require(agent_key)
        row.status = status
        await self.session.flush()
        return row

    async def record_health(self, agent_key: str, status: AgentStatus, *, latency_ms: float | None = None,
                            detail: dict | None = None) -> AgentHealthCheckRow:
        row = await self.require(agent_key)
        check = AgentHealthCheckRow(agent_id=row.id, status=status, latency_ms=latency_ms, detail=detail)
        row.status = status
        row.last_heartbeat_at = func.now()
        self.session.add(check)
        await self.session.flush()
        return check

    async def delete(self, agent_key: str) -> bool:
        result = await self.session.execute(delete(AgentRow).where(AgentRow.agent_key == agent_key))
        return result.rowcount > 0
