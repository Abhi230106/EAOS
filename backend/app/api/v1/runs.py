"""/api/v1/runs — asynchronous run API (D-05). Execution continues after the 202 response."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.run_schemas import AttemptOut, EventOut, RunCreate, RunOut, RunSummaryOut, SelectionOut
from app.db.repositories import RunRepository
from app.db.session import get_session
from app.runtime.run_manager import run_manager

router = APIRouter(tags=["runs"])


async def _run_out(session: AsyncSession, run_id: uuid.UUID) -> RunOut:
    session.expire_all()  # the runtime writes through other sessions
    run = await RunRepository(session).require_run(run_id)
    out = RunOut.model_validate(run)
    out.active = run_manager.is_active(run_id)
    return out


@router.post("/runs", response_model=RunOut, status_code=status.HTTP_202_ACCEPTED)
async def create_run(body: RunCreate, session: AsyncSession = Depends(get_session)):
    """Validate the plan, persist the run and start it in the background."""
    run = await run_manager.submit(body.plan, dataset_csv=body.dataset_csv, max_parallel=body.max_parallel,
                                   weights=body.weights)
    return await _run_out(session, run.id)


@router.get("/runs", response_model=list[RunSummaryOut])
async def list_runs(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                    session: AsyncSession = Depends(get_session)):
    return await RunRepository(session).list_runs(limit=limit, offset=offset)


@router.get("/runs/{run_id}", response_model=RunOut)
async def get_run(run_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return await _run_out(session, run_id)


@router.post("/runs/{run_id}/cancel", response_model=RunOut)
async def cancel_run(run_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """Cancel a pending/running run. 409 if it already finished."""
    await run_manager.cancel(run_id)
    return await _run_out(session, run_id)


@router.get("/runs/{run_id}/events", response_model=list[EventOut])
async def run_events(run_id: uuid.UUID, after_seq: int = Query(0, ge=0), limit: int = Query(500, ge=1, le=2000),
                     session: AsyncSession = Depends(get_session)):
    repo = RunRepository(session)
    await repo.require_run(run_id)
    return await repo.events_after(run_id, after_seq, limit=limit)


@router.get("/runs/{run_id}/tasks/{task_key}/attempts", response_model=list[AttemptOut])
async def task_attempts(run_id: uuid.UUID, task_key: str, session: AsyncSession = Depends(get_session)):
    repo = RunRepository(session)
    return await repo.attempts_for_task(await repo.get_task(run_id, task_key))


@router.get("/runs/{run_id}/selections", response_model=list[SelectionOut])
async def run_selections(run_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    repo = RunRepository(session)
    await repo.require_run(run_id)
    return await repo.selections_for_run(run_id)


@router.get("/runs/{run_id}/context")
async def run_context(run_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> dict:
    """Latest version of every context key (one key per succeeded task)."""
    repo = RunRepository(session)
    await repo.require_run(run_id)
    return await repo.context_snapshot(run_id)
