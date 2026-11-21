"""Agent registry tables."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.contracts.enums import AgentStatus, RuntimeType
from app.db.base import Base, created_at_col, str_enum, tz_datetime, updated_at_col, uuid_pk


class AgentRow(Base):
    __tablename__ = "agents"

    id: Mapped[uuid.UUID] = uuid_pk()
    agent_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False,
                                           comment="AgentContract.agent_id")
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    runtime_type: Mapped[RuntimeType] = mapped_column(str_enum(RuntimeType, "runtime_type"), nullable=False)
    status: Mapped[AgentStatus] = mapped_column(str_enum(AgentStatus, "agent_status"), nullable=False,
                                                default=AgentStatus.ONLINE)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    max_concurrency: Mapped[int] = mapped_column(Integer, nullable=False)
    timeout_s: Mapped[float] = mapped_column(Float, nullable=False)
    cost_hint: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    contract: Mapped[dict[str, Any]] = mapped_column(nullable=False,
                                                     comment="Full AgentContract snapshot (JSON)")
    last_heartbeat_at: Mapped[datetime | None] = tz_datetime()
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()

    capabilities: Mapped[list["AgentCapabilityRow"]] = relationship(
        back_populates="agent", cascade="all, delete-orphan", lazy="selectin"
    )


class AgentCapabilityRow(Base):
    __tablename__ = "agent_capabilities"

    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True)
    capability: Mapped[str] = mapped_column(String(128), primary_key=True)

    agent: Mapped[AgentRow] = relationship(back_populates="capabilities")

    __table_args__ = (Index("ix_agent_capabilities_capability", "capability"),)


class AgentHealthCheckRow(Base):
    __tablename__ = "agent_health_checks"

    id: Mapped[uuid.UUID] = uuid_pk()
    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[AgentStatus] = mapped_column(str_enum(AgentStatus, "agent_status"), nullable=False)
    latency_ms: Mapped[float | None] = mapped_column(Float)
    detail: Mapped[dict[str, Any] | None] = mapped_column()
    checked_at: Mapped[datetime] = created_at_col()

    __table_args__ = (Index("ix_agent_health_checks_agent_id_checked_at", "agent_id", "checked_at"),)
