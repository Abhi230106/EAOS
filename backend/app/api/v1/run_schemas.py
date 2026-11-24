"""Request/response models for /api/v1/runs."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.contracts.enums import FindingsKind, RunState, TaskState
from app.contracts.plan import PlanSpec
from app.contracts.selection import SelectionWeights


class RunCreate(BaseModel):
    plan: PlanSpec
    dataset_csv: str | None = Field(default=None, description="Optional CSV text made available to agents")
    max_parallel: int | None = Field(default=None, ge=1, le=32)
    weights: SelectionWeights | None = Field(default=None, description="Override the ranking weights for this run")


class _Orm(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RunTaskOut(_Orm):
    task_key: str
    title: str
    description: str
    state: TaskState
    required_capabilities: list[str]
    depends_on: list[str]
    inputs: dict[str, Any]
    optional: bool
    attempt_count: int
    assigned_agent_id: uuid.UUID | None
    output: dict[str, Any] | None
    findings_kind: FindingsKind | None
    error: dict[str, Any] | None
    started_at: datetime | None
    finished_at: datetime | None


class RunSummaryOut(_Orm):
    id: uuid.UUID
    objective: str
    planner: str
    state: RunState
    options: dict[str, Any]
    error: dict[str, Any] | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class RunOut(RunSummaryOut):
    active: bool = False
    dataset_id: uuid.UUID | None
    tasks: list[RunTaskOut]


class EventOut(_Orm):
    seq: int
    event_type: str
    message: str
    payload: dict[str, Any] | None
    run_task_id: uuid.UUID | None
    agent_id: uuid.UUID | None
    created_at: datetime


class AttemptOut(_Orm):
    attempt_no: int
    agent_key: str
    state: TaskState
    started_at: datetime
    finished_at: datetime | None
    duration_ms: float | None
    error: dict[str, Any] | None
    metrics: dict[str, Any] | None


class SelectionOut(_Orm):
    run_task_id: uuid.UUID
    attempt_no: int
    chosen_agent_id: uuid.UUID | None
    weights: dict[str, Any]
    ranked: list[Any]
    rejected: list[Any]
    created_at: datetime
