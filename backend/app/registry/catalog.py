"""Agent catalog: links executable implementations (process memory) to the
persisted registry (PostgreSQL).

* Implementations are Python objects and live only in this process.
* The database is the system of record for contracts, capabilities and health.
* An agent row with no loaded implementation is *not executable*; it is shown
  as OFFLINE with the reason, never silently routed to a stand-in.
"""
from __future__ import annotations

import time
from collections.abc import Iterable, Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import BaseAgent, HealthReport
from app.contracts.agent import AgentContract
from app.contracts.enums import AgentStatus, RuntimeType
from app.core.errors import EAOSError, ErrorCode
from app.core.logging import get_logger
from app.db.models import AgentHealthCheckRow, AgentRow
from app.db.repositories import AgentRepository

logger = get_logger(__name__)

NO_IMPLEMENTATION = "no implementation loaded in this process"


class AgentCatalog:
    def __init__(self, available_tools: Iterable[str] = ()):
        self._impls: dict[str, BaseAgent] = {}
        self._available_tools = list(available_tools)

    # ------------------------------------------------------- implementations
    def add(self, agent: BaseAgent) -> AgentContract:
        contract = agent.contract  # validates the declaration
        if contract.agent_id in self._impls:
            raise EAOSError(ErrorCode.CONFLICT, f"implementation '{contract.agent_id}' already loaded")
        self._impls[contract.agent_id] = agent
        return contract

    def remove(self, agent_key: str) -> None:
        self._impls.pop(agent_key, None)

    def get(self, agent_key: str) -> BaseAgent | None:
        return self._impls.get(agent_key)

    def is_executable(self, agent_key: str) -> bool:
        return agent_key in self._impls

    def keys(self) -> list[str]:
        return sorted(self._impls)

    def set_available_tools(self, tools: Iterable[str]) -> None:
        self._available_tools = list(tools)

    # -------------------------------------------------------------- database
    async def sync_to_db(self, session: AsyncSession) -> dict[str, list[str]]:
        """Upsert every loaded implementation's contract; mark orphaned in-process agents OFFLINE."""
        repo = AgentRepository(session)
        synced = []
        for key in self.keys():
            await repo.upsert_from_contract(self._impls[key].contract)
            synced.append(key)

        orphaned = []
        for row in await repo.list():
            if row.runtime_type == RuntimeType.PYTHON and row.agent_key not in self._impls:
                if row.status != AgentStatus.OFFLINE:
                    await self._record(session, row, HealthReport(AgentStatus.OFFLINE, {"reason": NO_IMPLEMENTATION}), None)
                orphaned.append(row.agent_key)
        await session.flush()
        logger.info("agent catalog synced", extra={"synced": len(synced), "orphaned": len(orphaned)})
        return {"synced": synced, "orphaned": orphaned}

    async def check_health(self, session: AsyncSession, agent_key: str) -> AgentHealthCheckRow:
        """Run the agent's own health check (or report missing implementation) and persist it."""
        row = await AgentRepository(session).require(agent_key)
        impl = self._impls.get(agent_key)
        if impl is None:
            report, latency = HealthReport(AgentStatus.OFFLINE, {"reason": NO_IMPLEMENTATION}), None
        else:
            started = time.perf_counter()
            try:
                report = await impl.health_check(self._available_tools)
            except Exception as exc:  # noqa: BLE001 — a crashing check is itself a health signal
                report = HealthReport(AgentStatus.OFFLINE, {"error": f"{type(exc).__name__}: {exc}"})
            latency = round((time.perf_counter() - started) * 1000, 3)
        return await self._record(session, row, report, latency)

    async def check_all(self, session: AsyncSession) -> list[AgentHealthCheckRow]:
        rows = await AgentRepository(session).list()
        return [await self.check_health(session, r.agent_key) for r in rows]

    async def _record(self, session: AsyncSession, row: AgentRow, report: HealthReport,
                      latency_ms: float | None) -> AgentHealthCheckRow:
        return await AgentRepository(session).record_health(
            row.agent_key, report.status, latency_ms=latency_ms, detail=report.detail
        )

    # -------------------------------------------------------- registration
    async def register_contract(self, session: AsyncSession, contract: AgentContract) -> AgentRow:
        """Register a new agent declaration. Fails with CONFLICT if the key exists."""
        repo = AgentRepository(session)
        if await repo.get_by_key(contract.agent_id) is not None:
            raise EAOSError(ErrorCode.CONFLICT, f"agent '{contract.agent_id}' is already registered")
        row = await repo.upsert_from_contract(contract)
        await self.check_health(session, contract.agent_id)
        return row

    async def update_contract(self, session: AsyncSession, contract: AgentContract) -> AgentRow:
        repo = AgentRepository(session)
        await repo.require(contract.agent_id)
        impl = self._impls.get(contract.agent_id)
        if impl is not None and impl.contract != contract:
            raise EAOSError(ErrorCode.CONFLICT,
                            f"agent '{contract.agent_id}' is defined in code; change its class, not the registry")
        row = await repo.upsert_from_contract(contract)
        await self.check_health(session, contract.agent_id)
        return row

    async def unregister(self, session: AsyncSession, agent_key: str) -> None:
        if self.is_executable(agent_key):
            raise EAOSError(ErrorCode.CONFLICT,
                            f"agent '{agent_key}' is defined in code and would be re-registered on restart; "
                            "disable it instead")
        if not await AgentRepository(session).delete(agent_key):
            raise EAOSError(ErrorCode.NOT_FOUND, f"agent '{agent_key}' is not registered")

    async def discover(self, session: AsyncSession, capabilities: Sequence[str]) -> list[AgentRow]:
        """Enabled agents declaring *all* requested capabilities (no ranking — that is Stage 5)."""
        return list(await AgentRepository(session).find_with_all_capabilities(capabilities))


def _default_catalog() -> AgentCatalog:
    from app.tools.fabric import tool_fabric
    return AgentCatalog(tool_fabric.available_tools())


# Process-wide catalog; populated at startup from app.agents.builtin.
agent_catalog = _default_catalog()
