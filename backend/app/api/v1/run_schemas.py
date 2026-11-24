"""Request/response models for /api/v1/runs."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.contracts.enums import FindingsKind, RunState, TaskState
from app.contracts.plan import PlanSpec
from app.contracts.selection import SelectionWeights


class RunCreate(BaseModel):
    """Either a ready ``plan``, or an ``objective`` for the planner to decompose."""

    plan: PlanSpec | None = None
    objective: str | None = Field(default=None, min_length=1, max_length=2000)
    planner: Literal["auto", "llm", "rule"] = "auto"
    dataset_csv: str | None = Field(default=None, description="Optional CSV text made available to agents")
    artifacts: dict[str, str] | None = Field(default=None, description="Named text inputs: file name -> content")
    max_parallel: int | None = Field(default=None, ge=1, le=32)
    weights: SelectionWeights | None = Field(default=None, description="Override the ranking weights for this run")
    selection_strategy: Literal["greedy", "thompson"] | None = Field(
        default=None, description="Override the selection strategy for this run (default: SELECTION_STRATEGY)")

    @model_validator(mode="after")
    def _plan_xor_objective(self) -> "RunCreate":
        if (self.plan is None) == (self.objective is None):
            raise ValueError("give exactly one of 'plan' or 'objective'")
        return self


class PlanRequest(BaseModel):
    objective: str = Field(min_length=1, max_length=2000)
    dataset_csv: str | None = None
    artifacts: dict[str, str] | None = None
    planner: Literal["auto", "llm", "rule"] = "auto"


class PlanOut(BaseModel):
    plan: PlanSpec
    planner_requested: str
    planner_used: str
    fallback_reason: str | None
    warnings: list[str]
    attempts: list[dict[str, Any]]
    rationale_kind: str


class _Orm(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RunTaskOut(_Orm):
    id: uuid.UUID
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
    assigned_agent_key: str | None = None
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
