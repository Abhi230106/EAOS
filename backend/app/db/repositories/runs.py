"""Persistence for runs, tasks, attempts, routing decisions, events and shared context.

Methods flush but never commit: the runtime groups related writes (attempt +
output + context + event) into one transaction.
"""
from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.enums import RunState, TaskState, can_transition
from app.contracts.plan import InputRef, PlanSpec
from app.core.errors import EAOSError, ErrorCode
from app.telemetry.bus import mark_pending
from app.db.models import (
    ContextEntryRow, ExecutionEventRow, RunRow, RunTaskRow, SelectionDecisionRow, TaskAttemptRow,
)

_TERMINAL_RUN_STATES = {RunState.SUCCEEDED, RunState.PARTIALLY_SUCCEEDED, RunState.FAILED, RunState.CANCELLED}


def _serialise_inputs(inputs: dict[str, Any]) -> dict[str, Any]:
    return {
        name: ({"ref": value.ref} if isinstance(value, InputRef) else {"value": value})
        for name, value in inputs.items()
    }


class RunRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    # ------------------------------------------------------------------ runs
    async def create_run(self, plan: PlanSpec, *, dataset_id: uuid.UUID | None = None,
                         workflow_id: uuid.UUID | None = None, options: dict[str, Any] | None = None) -> RunRow:
        run = RunRow(objective=plan.objective, planner=plan.planner, dataset_id=dataset_id,
                     workflow_id=workflow_id, options=options or {}, state=RunState.PENDING)
        run.tasks = [
            RunTaskRow(
                position=i, task_key=t.key, title=t.title, description=t.description,
                required_capabilities=list(t.required_capabilities), depends_on=list(t.depends_on),
                inputs=_serialise_inputs(t.inputs), optional=t.optional, timeout_s=t.timeout_s,
                retry_policy=t.retry.model_dump() if t.retry else None, state=TaskState.PENDING,
            )
            for i, t in enumerate(plan.tasks)
        ]
        self.session.add(run)
        await self.session.flush()
        return run

    async def get_run(self, run_id: uuid.UUID) -> RunRow | None:
        return await self.session.get(RunRow, run_id)

    async def require_run(self, run_id: uuid.UUID) -> RunRow:
        run = await self.get_run(run_id)
        if run is None:
            raise EAOSError(ErrorCode.NOT_FOUND, f"run '{run_id}' not found")
        return run

    async def list_runs(self, *, limit: int = 50, offset: int = 0) -> Sequence[RunRow]:
        stmt = select(RunRow).order_by(RunRow.created_at.desc()).limit(limit).offset(offset)
        return (await self.session.execute(stmt)).scalars().all()

    async def set_run_state(self, run_id: uuid.UUID, state: RunState, *, error: dict | None = None) -> RunRow:
        run = await self.require_run(run_id)
        if run.state in _TERMINAL_RUN_STATES:
            raise EAOSError(ErrorCode.INVALID_STATE_TRANSITION,
                            f"run {run_id} is already {run.state.value}; cannot move to {state.value}")
        run.state = state
        if state == RunState.RUNNING and run.started_at is None:
            run.started_at = func.now()
        if state in _TERMINAL_RUN_STATES:
            run.finished_at = func.now()
        if error is not None:
            run.error = error
        await self.session.flush()
        return run

    async def interrupted_runs(self) -> Sequence[RunRow]:
        """Runs left RUNNING/PENDING by a previous process (used for startup recovery)."""
        stmt = select(RunRow).where(RunRow.state.in_([RunState.RUNNING, RunState.PENDING]))
        return (await self.session.execute(stmt)).scalars().all()

    # ----------------------------------------------------------------- tasks
    async def get_task(self, run_id: uuid.UUID, task_key: str) -> RunTaskRow:
        stmt = select(RunTaskRow).where(RunTaskRow.run_id == run_id, RunTaskRow.task_key == task_key)
        task = (await self.session.execute(stmt)).scalar_one_or_none()
        if task is None:
            raise EAOSError(ErrorCode.NOT_FOUND, f"task '{task_key}' not found in run {run_id}")
        return task

    async def transition_task(self, task: RunTaskRow, target: TaskState, **fields: Any) -> RunTaskRow:
        """Move a task to ``target``, enforcing the lifecycle table. Extra fields are set too."""
        await self.session.refresh(task, with_for_update=True)
        if not can_transition(task.state, target):
            raise EAOSError(ErrorCode.INVALID_STATE_TRANSITION,
                            f"task '{task.task_key}': {task.state.value} -> {target.value} is not allowed")
        task.state = target
        if target == TaskState.RUNNING and task.started_at is None:
            task.started_at = func.now()
        if target.is_terminal:
            task.finished_at = func.now()
        for name, value in fields.items():
            if not hasattr(task, name):
                raise AttributeError(f"RunTaskRow has no field '{name}'")
            setattr(task, name, value)
        await self.session.flush()
        return task

    # -------------------------------------------------------------- attempts
    async def start_attempt(self, task: RunTaskRow, *, agent_id: uuid.UUID | None, agent_key: str) -> TaskAttemptRow:
        task.attempt_count += 1
        attempt = TaskAttemptRow(run_task_id=task.id, run_id=task.run_id, attempt_no=task.attempt_count,
                                 agent_id=agent_id, agent_key=agent_key, state=TaskState.RUNNING)
        self.session.add(attempt)
        await self.session.flush()
        return attempt

    async def finish_attempt(self, attempt: TaskAttemptRow, state: TaskState, *, duration_ms: float | None = None,
                             error: dict | None = None, metrics: dict | None = None) -> TaskAttemptRow:
        if not state.is_terminal and state != TaskState.RETRYING:
            raise EAOSError(ErrorCode.INVALID_STATE_TRANSITION,
                            f"an attempt cannot finish in state {state.value}")
        attempt.state = state
        attempt.finished_at = func.now()
        attempt.duration_ms = duration_ms
        attempt.error = error
        attempt.metrics = metrics
        await self.session.flush()
        return attempt

    async def attempts_for_task(self, task: RunTaskRow) -> Sequence[TaskAttemptRow]:
        stmt = select(TaskAttemptRow).where(TaskAttemptRow.run_task_id == task.id).order_by(TaskAttemptRow.attempt_no)
        return (await self.session.execute(stmt)).scalars().all()

    # ------------------------------------------------------------- selection
    async def record_selection(self, task: RunTaskRow, *, attempt_no: int, chosen_agent_id: uuid.UUID | None,
                               weights: dict, ranked: list, rejected: list) -> SelectionDecisionRow:
        row = SelectionDecisionRow(run_id=task.run_id, run_task_id=task.id, attempt_no=attempt_no,
                                   chosen_agent_id=chosen_agent_id, weights=weights, ranked=ranked, rejected=rejected)
        self.session.add(row)
        await self.session.flush()
        return row

    async def selections_for_run(self, run_id: uuid.UUID) -> Sequence[SelectionDecisionRow]:
        stmt = select(SelectionDecisionRow).where(SelectionDecisionRow.run_id == run_id).order_by(
            SelectionDecisionRow.created_at)
        return (await self.session.execute(stmt)).scalars().all()

    # ---------------------------------------------------------------- events
    async def append_event(self, run_id: uuid.UUID, event_type: str, message: str = "", *,
                           payload: dict | None = None, run_task_id: uuid.UUID | None = None,
                           agent_id: uuid.UUID | None = None) -> ExecutionEventRow:
        event = ExecutionEventRow(run_id=run_id, event_type=event_type, message=message, payload=payload,
                                  run_task_id=run_task_id, agent_id=agent_id)
        self.session.add(event)
        await self.session.flush()
        await self.session.refresh(event, attribute_names=["seq", "created_at"])
        mark_pending(self.session.info, run_id)  # stream listeners are woken after commit
        return event

    async def events_since(self, after_seq: int = 0, *, run_id: uuid.UUID | None = None,
                           limit: int = 500) -> Sequence[ExecutionEventRow]:
        """Events with seq > after_seq, for one run or (run_id=None) all runs, in seq order."""
        stmt = select(ExecutionEventRow).where(ExecutionEventRow.seq > after_seq)
        if run_id is not None:
            stmt = stmt.where(ExecutionEventRow.run_id == run_id)
        return (await self.session.execute(stmt.order_by(ExecutionEventRow.seq).limit(limit))).scalars().all()

    async def events_after(self, run_id: uuid.UUID, after_seq: int = 0, *, limit: int = 500) -> Sequence[ExecutionEventRow]:
        stmt = (select(ExecutionEventRow)
                .where(ExecutionEventRow.run_id == run_id, ExecutionEventRow.seq > after_seq)
                .order_by(ExecutionEventRow.seq).limit(limit))
        return (await self.session.execute(stmt)).scalars().all()

    # --------------------------------------------------------------- context
    async def put_context(self, run_id: uuid.UUID, key: str, value: dict[str, Any], *,
                          written_by_task_id: uuid.UUID | None = None) -> ContextEntryRow:
        """Append a new version of ``key``.

        Concurrent writers to the same (run, key) are serialised with a
        transaction-scoped advisory lock, so version numbers are gap-free and
        never collide. The lock is released when the caller's transaction ends.
        """
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
            {"k": f"context:{run_id}:{key}"},
        )
        current = (await self.session.execute(
            select(func.coalesce(func.max(ContextEntryRow.version), 0))
            .where(ContextEntryRow.run_id == run_id, ContextEntryRow.key == key)
        )).scalar_one()
        entry = ContextEntryRow(run_id=run_id, key=key, version=current + 1, value=value,
                                written_by_task_id=written_by_task_id)
        self.session.add(entry)
        await self.session.flush()
        return entry

    async def get_context(self, run_id: uuid.UUID, key: str, *, version: int | None = None) -> ContextEntryRow | None:
        stmt = select(ContextEntryRow).where(ContextEntryRow.run_id == run_id, ContextEntryRow.key == key)
        stmt = stmt.where(ContextEntryRow.version == version) if version is not None else stmt.order_by(
            ContextEntryRow.version.desc()).limit(1)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def context_snapshot(self, run_id: uuid.UUID) -> dict[str, dict[str, Any]]:
        """Latest version of every key in the run's context."""
        latest = (select(ContextEntryRow.key, func.max(ContextEntryRow.version).label("v"))
                  .where(ContextEntryRow.run_id == run_id).group_by(ContextEntryRow.key).subquery())
        stmt = select(ContextEntryRow).join(
            latest, (ContextEntryRow.key == latest.c.key) & (ContextEntryRow.version == latest.c.v)
        ).where(ContextEntryRow.run_id == run_id)
        rows = (await self.session.execute(stmt)).scalars().all()
        return {r.key: r.value for r in rows}
