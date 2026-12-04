"""/api/v1/runs — asynchronous run API (D-05). Execution continues after the 202 response."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.run_schemas import (
    AttemptOut, EventOut, PlanOut, PlanRequest, RunCreate, RunOut, RunSummaryOut, SelectionOut,
)
from app.core.errors import EAOSError, ErrorCode
from app.llm.gateway import LLMGateway, get_llm_gateway
from app.planning.llm_planner import plan_objective
from app.registry.catalog import agent_catalog
from app.reporting.explain import explain_run, stored_explanation
from app.selection.selector import capability_view
from app.db.models import AgentRow
from app.db.repositories import RunRepository
from app.db.session import get_session
from app.runtime.run_manager import run_manager

router = APIRouter(tags=["runs"])


async def _run_out(session: AsyncSession, run_id: uuid.UUID) -> RunOut:
    session.expire_all()  # the runtime writes through other sessions
    run = await RunRepository(session).require_run(run_id)
    out = RunOut.model_validate(run)
    out.active = run_manager.is_active(run_id)
    ids = {t.assigned_agent_id for t in out.tasks if t.assigned_agent_id}
    if ids:
        keys = dict((await session.execute(select(AgentRow.id, AgentRow.agent_key).where(AgentRow.id.in_(ids)))).all())
        for t in out.tasks:
            t.assigned_agent_key = keys.get(t.assigned_agent_id)
    return out


@router.post("/runs", response_model=RunOut, status_code=status.HTTP_202_ACCEPTED)
async def create_run(body: RunCreate, request: Request, session: AsyncSession = Depends(get_session),
                     gateway: LLMGateway = Depends(get_llm_gateway)):
    """Plan (if an objective is given), validate, persist the run and start it in the background.

    Planning with an LLM happens inside this request and can take tens of seconds on a
    cold local model; execution itself is asynchronous.
    """
    plan, planning = body.plan, None
    if plan is None:
        assert body.objective is not None
        view = await capability_view(session, agent_catalog)
        outcome = await plan_objective(body.objective, body.dataset_csv, mode=body.planner, view=view,
                                       gateway=gateway, artifacts=body.artifacts)
        plan, planning = outcome.plan, outcome.summary()
    principal = getattr(request.state, "principal", None)
    run = await run_manager.submit(plan, dataset_csv=body.dataset_csv, artifacts=body.artifacts,
                                   created_by=principal.name if principal else None,
                                   max_parallel=body.max_parallel,
                                   weights=body.weights, selection_strategy=body.selection_strategy,
                                   planning=planning)
    return await _run_out(session, run.id)


@router.post("/plans", response_model=PlanOut)
async def make_plan(body: PlanRequest, session: AsyncSession = Depends(get_session),
                    gateway: LLMGateway = Depends(get_llm_gateway)):
    """Plan an objective without running it: the plan, which planner produced it, and any issues."""
    view = await capability_view(session, agent_catalog)
    outcome = await plan_objective(body.objective, body.dataset_csv, mode=body.planner, view=view, gateway=gateway,
                                   artifacts=body.artifacts)
    return PlanOut(plan=outcome.plan, **outcome.summary())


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


@router.get("/runs/{run_id}/explanation")
async def get_run_explanation(run_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> dict:
    """The stored plain-language explanation of this run (model-generated, D-33), or 404 if none yet."""
    value = await stored_explanation(session, run_id)
    if value is None:
        raise EAOSError(ErrorCode.NOT_FOUND, "no explanation yet; POST to this URL to generate one")
    return value


@router.post("/runs/{run_id}/explanation")
async def create_run_explanation(run_id: uuid.UUID, session: AsyncSession = Depends(get_session),
                                 gateway: LLMGateway = Depends(get_llm_gateway)) -> dict:
    """Ask the model to explain the finished run in plain language (takes ~20-60 s on a local model)."""
    return await explain_run(session, run_id, gateway)
