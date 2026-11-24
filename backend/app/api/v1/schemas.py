"""Response DTOs for /api/v1. Requests reuse the domain contracts directly."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.contracts.enums import AgentStatus, RuntimeType
from app.db.models import AgentHealthCheckRow, AgentRow
from app.registry.catalog import AgentCatalog
from app.runtime.faults import fault_injector


class AgentOut(BaseModel):
    agent_key: str
    name: str
    version: str
    description: str
    runtime_type: RuntimeType
    status: AgentStatus
    enabled: bool
    executable: bool
    capabilities: list[str]
    permitted_tools: list[str]
    max_concurrency: int
    timeout_s: float
    cost_hint: float
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    last_heartbeat_at: datetime | None
    created_at: datetime
    updated_at: datetime
    fault: dict[str, Any] | None = None  # active simulated fault (D-32), if an operator set one

    @classmethod
    def from_row(cls, row: AgentRow, catalog: AgentCatalog) -> "AgentOut":
        c = row.contract
        return cls(
            agent_key=row.agent_key, name=row.name, version=row.version, description=row.description,
            runtime_type=row.runtime_type, status=row.status, enabled=row.enabled,
            executable=catalog.is_executable(row.agent_key),
            capabilities=sorted(cap.capability for cap in row.capabilities),
            permitted_tools=list(c.get("permitted_tools", [])), max_concurrency=row.max_concurrency,
            timeout_s=row.timeout_s, cost_hint=row.cost_hint,
            input_schema=c.get("input_schema", {}), output_schema=c.get("output_schema", {}),
            last_heartbeat_at=row.last_heartbeat_at, created_at=row.created_at, updated_at=row.updated_at,
            fault=(spec.as_dict() if (spec := fault_injector.get(row.agent_key)) else None),
        )


class FaultIn(BaseModel):
    """Simulated degradation of one agent instance (D-32). Both zero clears it."""

    failure_rate: float = Field(0.0, ge=0.0, le=1.0, description="share of attempts that fail (0-1)")
    latency_ms: float = Field(0.0, ge=0.0, le=60_000, description="delay added to every attempt")


class AgentPatch(BaseModel):
    enabled: bool


class HealthCheckOut(BaseModel):
    status: AgentStatus
    latency_ms: float | None
    detail: dict[str, Any] | None
    checked_at: datetime

    @classmethod
    def from_row(cls, row: AgentHealthCheckRow) -> "HealthCheckOut":
        return cls(status=row.status, latency_ms=row.latency_ms, detail=row.detail, checked_at=row.checked_at)


class AgentHealthOut(BaseModel):
    agent_key: str
    status: AgentStatus
    executable: bool
    last_heartbeat_at: datetime | None
    recent_checks: list[HealthCheckOut]


class CapabilityOut(BaseModel):
    capability: str
    agents: list[str]


class DiscoveryOut(BaseModel):
    required_capabilities: list[str]
    candidates: list[AgentOut]
    note: str = "Capability match only; eligibility filtering and ranking are applied by the selector."
