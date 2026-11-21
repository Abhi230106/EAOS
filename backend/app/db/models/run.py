"""Execution history: runs, their tasks, attempts, routing decisions, context."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger, Boolean, Float, ForeignKey, Identity, Index, Integer, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.contracts.enums import FindingsKind, RunState, TaskState
from app.db.base import Base, created_at_col, str_enum, tz_datetime, uuid_pk


class RunRow(Base):
    __tablename__ = "runs"

    id: Mapped[uuid.UUID] = uuid_pk()
    workflow_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("workflows.id", ondelete="SET NULL"))
    dataset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("datasets.id", ondelete="SET NULL"))
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[RunState] = mapped_column(str_enum(RunState, "run_state"), nullable=False,
                                            default=RunState.PENDING)
    planner: Mapped[str] = mapped_column(String(16), nullable=False, comment="rule | llm | manual")
    options: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict,
                                                    comment="max_parallel, weight overrides, ...")
    error: Mapped[dict[str, Any] | None] = mapped_column()
    created_at: Mapped[datetime] = created_at_col()
    started_at: Mapped[datetime | None] = tz_datetime()
    finished_at: Mapped[datetime | None] = tz_datetime()

    tasks: Mapped[list["RunTaskRow"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", lazy="selectin", order_by="RunTaskRow.position"
    )

    __table_args__ = (
        Index("ix_runs_state", "state"),
        Index("ix_runs_created_at", "created_at"),
    )


class RunTaskRow(Base):
    __tablename__ = "run_tasks"

    id: Mapped[uuid.UUID] = uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    task_key: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    required_capabilities: Mapped[list[Any]] = mapped_column(nullable=False)
    depends_on: Mapped[list[Any]] = mapped_column(nullable=False, default=list)
    inputs: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    optional: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    timeout_s: Mapped[float | None] = mapped_column(Float)
    retry_policy: Mapped[dict[str, Any] | None] = mapped_column()
    state: Mapped[TaskState] = mapped_column(str_enum(TaskState, "task_state"), nullable=False,
                                             default=TaskState.PENDING)
    assigned_agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"))
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output: Mapped[dict[str, Any] | None] = mapped_column()
    findings_kind: Mapped[FindingsKind | None] = mapped_column(str_enum(FindingsKind, "findings_kind"))
    error: Mapped[dict[str, Any] | None] = mapped_column()
    started_at: Mapped[datetime | None] = tz_datetime()
    finished_at: Mapped[datetime | None] = tz_datetime()

    run: Mapped[RunRow] = relationship(back_populates="tasks")

    __table_args__ = (
        UniqueConstraint("run_id", "task_key"),
        Index("ix_run_tasks_run_id_state", "run_id", "state"),
    )


class TaskAttemptRow(Base):
    __tablename__ = "task_attempts"

    id: Mapped[uuid.UUID] = uuid_pk()
    run_task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("run_tasks.id", ondelete="CASCADE"), nullable=False)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"))
    agent_key: Mapped[str] = mapped_column(String(128), nullable=False,
                                           comment="Kept even if the agent row is later deleted")
    state: Mapped[TaskState] = mapped_column(str_enum(TaskState, "task_state"), nullable=False)
    started_at: Mapped[datetime] = created_at_col()
    finished_at: Mapped[datetime | None] = tz_datetime()
    duration_ms: Mapped[float | None] = mapped_column(Float)
    error: Mapped[dict[str, Any] | None] = mapped_column()
    metrics: Mapped[dict[str, Any] | None] = mapped_column()

    __table_args__ = (
        UniqueConstraint("run_task_id", "attempt_no"),
        Index("ix_task_attempts_agent_id_started_at", "agent_id", "started_at"),
        Index("ix_task_attempts_run_id", "run_id"),
    )


class SelectionDecisionRow(Base):
    __tablename__ = "selection_decisions"

    id: Mapped[uuid.UUID] = uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), nullable=False)
    run_task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("run_tasks.id", ondelete="CASCADE"), nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    chosen_agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"))
    weights: Mapped[dict[str, Any]] = mapped_column(nullable=False)
    ranked: Mapped[list[Any]] = mapped_column(nullable=False, comment="eligible candidates with feature scores")
    rejected: Mapped[list[Any]] = mapped_column(nullable=False, comment="ineligible agents with reasons")
    created_at: Mapped[datetime] = created_at_col()

    __table_args__ = (Index("ix_selection_decisions_run_id", "run_id"),)


class ExecutionEventRow(Base):
    """Append-only event log. ``seq`` gives a total order for streaming/resume."""

    __tablename__ = "execution_events"

    id: Mapped[uuid.UUID] = uuid_pk()
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), unique=True, nullable=False)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), nullable=False)
    run_task_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("run_tasks.id", ondelete="CASCADE"))
    agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"))
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[dict[str, Any] | None] = mapped_column()
    created_at: Mapped[datetime] = created_at_col()

    __table_args__ = (Index("ix_execution_events_run_id_seq", "run_id", "seq"),)


class ContextEntryRow(Base):
    """Versioned, run-scoped shared context. New writes add a version; nothing is overwritten."""

    __tablename__ = "context_entries"

    id: Mapped[uuid.UUID] = uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), nullable=False)
    key: Mapped[str] = mapped_column(String(200), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    value: Mapped[dict[str, Any]] = mapped_column(nullable=False)
    written_by_task_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("run_tasks.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = created_at_col()

    __table_args__ = (UniqueConstraint("run_id", "key", "version"),)
