"""Persistence tests against a real PostgreSQL database (marker: db)."""
import asyncio
import uuid

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.contracts.agent import AgentContract
from app.contracts.enums import AgentStatus, RunState, TaskState
from app.contracts.plan import InputRef, PlanSpec, TaskSpec
from app.core.errors import EAOSError, ErrorCode
from app.db.models import AgentRow, ContextEntryRow, ExecutionEventRow, RunTaskRow, TaskAttemptRow
from app.db.repositories import AgentRepository, RunRepository
from app.db.session import database_status

pytestmark = pytest.mark.db


def _contract(key="profiler", caps=("data_profiling",), **kw) -> AgentContract:
    return AgentContract(agent_id=key, name=key.title(), capabilities=caps, **kw)


def _plan() -> PlanSpec:
    return PlanSpec(
        objective="analyse incidents",
        planner="rule",
        tasks=[
            TaskSpec(key="ingest", title="Ingest", required_capabilities=["data_ingestion"]),
            TaskSpec(key="profile", title="Profile", required_capabilities=["data_profiling"],
                     depends_on=["ingest"], inputs={"records": InputRef(ref="ingest.records"), "limit": 5}),
            TaskSpec(key="stats", title="Stats", required_capabilities=["statistical_analysis"],
                     depends_on=["profile"], optional=True),
        ],
    )


# ------------------------------------------------------------------ schema

async def test_schema_is_at_head(db_engine):
    status = await database_status(db_engine)
    assert status["ok"] and status["reachable"]
    assert status["revision"]


async def test_check_constraint_rejects_unknown_task_state(session):
    run = await RunRepository(session).create_run(_plan())
    with pytest.raises(IntegrityError):
        await session.execute(text("UPDATE run_tasks SET state = 'DONE' WHERE run_id = :r"), {"r": run.id})
    await session.rollback()


# ------------------------------------------------------------------ agents

async def test_agent_upsert_creates_then_updates_capabilities(session):
    repo = AgentRepository(session)
    row = await repo.upsert_from_contract(_contract(caps=("data_profiling", "statistics")))
    await session.commit()
    first_id = row.id
    assert {c.capability for c in row.capabilities} == {"data_profiling", "statistics"}
    assert row.contract["agent_id"] == "profiler"

    row = await repo.upsert_from_contract(_contract(caps=("data_profiling", "schema_validation"), version="1.1.0"))
    await session.commit()
    assert row.id == first_id  # updated in place, not duplicated
    assert row.version == "1.1.0"
    assert {c.capability for c in row.capabilities} == {"data_profiling", "schema_validation"}
    assert (await session.execute(select(func.count()).select_from(AgentRow))).scalar_one() == 1


async def test_find_with_all_capabilities_requires_every_capability(session):
    repo = AgentRepository(session)
    await repo.upsert_from_contract(_contract("a", ("x", "y")))
    await repo.upsert_from_contract(_contract("b", ("x",)))
    disabled = await repo.upsert_from_contract(_contract("c", ("x", "y")))
    disabled.enabled = False
    await session.commit()

    assert [a.agent_key for a in await repo.find_with_all_capabilities(["x", "y"])] == ["a"]
    assert [a.agent_key for a in await repo.find_with_all_capabilities(["x"])] == ["a", "b"]
    assert await repo.find_with_all_capabilities(["nobody_has_this"]) == []
    assert await repo.all_capabilities() == ["x", "y"]


async def test_health_check_updates_status_and_heartbeat(session):
    repo = AgentRepository(session)
    await repo.upsert_from_contract(_contract())
    await repo.record_health("profiler", AgentStatus.DEGRADED, latency_ms=12.5)
    await session.commit()
    row = await repo.require("profiler")
    await session.refresh(row)
    assert row.status == AgentStatus.DEGRADED
    assert row.last_heartbeat_at is not None and row.last_heartbeat_at.utcoffset().total_seconds() == 0
    with pytest.raises(EAOSError) as exc:
        await repo.require("ghost")
    assert exc.value.code == ErrorCode.NOT_FOUND


# -------------------------------------------------------------------- runs

async def test_create_run_persists_tasks_in_order_with_serialised_inputs(session):
    run = await RunRepository(session).create_run(_plan(), options={"max_parallel": 4})
    await session.commit()
    assert run.state == RunState.PENDING
    assert [t.task_key for t in run.tasks] == ["ingest", "profile", "stats"]
    profile = run.tasks[1]
    assert profile.depends_on == ["ingest"]
    assert profile.inputs == {"records": {"ref": "ingest.records"}, "limit": {"value": 5}}
    assert run.tasks[2].optional is True
    assert run.created_at.utcoffset().total_seconds() == 0  # timestamptz, UTC


async def test_task_lifecycle_transitions_are_enforced(session):
    repo = RunRepository(session)
    run = await repo.create_run(_plan())
    task = run.tasks[0]

    await repo.transition_task(task, TaskState.READY)
    await repo.transition_task(task, TaskState.RUNNING)
    await repo.transition_task(task, TaskState.SUCCEEDED, output={"records": []})
    await session.commit()
    await session.refresh(task)
    assert task.state == TaskState.SUCCEEDED and task.output == {"records": []}
    assert task.started_at is not None and task.finished_at is not None

    with pytest.raises(EAOSError) as exc:
        await repo.transition_task(task, TaskState.RUNNING)  # terminal is final
    assert exc.value.code == ErrorCode.INVALID_STATE_TRANSITION

    with pytest.raises(EAOSError):
        await repo.transition_task(run.tasks[1], TaskState.SUCCEEDED)  # PENDING -> SUCCEEDED skips steps


async def test_run_state_terminal_is_final(session):
    repo = RunRepository(session)
    run = await repo.create_run(_plan())
    await repo.set_run_state(run.id, RunState.RUNNING)
    await repo.set_run_state(run.id, RunState.FAILED, error={"code": "AGENT_ERROR"})
    await session.commit()
    await session.refresh(run)
    assert run.started_at and run.finished_at and run.error == {"code": "AGENT_ERROR"}
    with pytest.raises(EAOSError):
        await repo.set_run_state(run.id, RunState.SUCCEEDED)


async def test_attempts_are_numbered_and_survive_agent_deletion(session):
    agents, runs = AgentRepository(session), RunRepository(session)
    agent = await agents.upsert_from_contract(_contract("ingestor", ("data_ingestion",)))
    run = await runs.create_run(_plan())
    task = run.tasks[0]

    a1 = await runs.start_attempt(task, agent_id=agent.id, agent_key=agent.agent_key)
    await runs.finish_attempt(a1, TaskState.RETRYING, duration_ms=5.0, error={"code": "TIMEOUT"})
    a2 = await runs.start_attempt(task, agent_id=agent.id, agent_key=agent.agent_key)
    await runs.finish_attempt(a2, TaskState.SUCCEEDED, duration_ms=3.0)
    await session.commit()
    assert [a.attempt_no for a in await runs.attempts_for_task(task)] == [1, 2]
    assert task.attempt_count == 2

    await agents.delete("ingestor")
    await session.commit()
    rows = (await session.execute(select(TaskAttemptRow).order_by(TaskAttemptRow.attempt_no))).scalars().all()
    for r in rows:
        await session.refresh(r)
    assert [(r.agent_id, r.agent_key) for r in rows] == [(None, "ingestor"), (None, "ingestor")]

    with pytest.raises(EAOSError):
        await runs.finish_attempt(a2, TaskState.RUNNING)


async def test_selection_decision_round_trip(session):
    runs = RunRepository(session)
    run = await runs.create_run(_plan())
    await runs.record_selection(run.tasks[0], attempt_no=1, chosen_agent_id=None,
                                weights={"capability": 0.4}, ranked=[], rejected=[{"agent": "x", "reason": "OFFLINE"}])
    await session.commit()
    [decision] = await runs.selections_for_run(run.id)
    assert decision.rejected[0]["reason"] == "OFFLINE"


async def test_events_have_monotonic_sequence_and_resume(session):
    runs = RunRepository(session)
    run = await runs.create_run(_plan())
    seqs = [(await runs.append_event(run.id, "TASK_READY", f"e{i}")).seq for i in range(5)]
    await session.commit()
    assert seqs == sorted(seqs) and len(set(seqs)) == 5
    after = await runs.events_after(run.id, after_seq=seqs[1])
    assert [e.message for e in after] == ["e2", "e3", "e4"]


# ----------------------------------------------------------------- context

async def test_context_is_versioned_and_run_scoped(session):
    runs = RunRepository(session)
    run_a, run_b = await runs.create_run(_plan()), await runs.create_run(_plan())
    await runs.put_context(run_a.id, "ingest", {"rows": 10})
    await runs.put_context(run_a.id, "ingest", {"rows": 12})
    await runs.put_context(run_b.id, "ingest", {"rows": 99})
    await session.commit()

    latest = await runs.get_context(run_a.id, "ingest")
    assert (latest.version, latest.value) == (2, {"rows": 12})
    assert (await runs.get_context(run_a.id, "ingest", version=1)).value == {"rows": 10}
    assert await runs.context_snapshot(run_a.id) == {"ingest": {"rows": 12}}
    assert await runs.context_snapshot(run_b.id) == {"ingest": {"rows": 99}}  # no cross-run leakage


async def test_concurrent_context_writers_get_distinct_versions(sessionmaker):
    async with sessionmaker() as s:
        run = await RunRepository(s).create_run(_plan())
        await s.commit()
        run_id = run.id

    async def write(n: int) -> None:
        async with sessionmaker() as s:
            await RunRepository(s).put_context(run_id, "shared", {"writer": n})
            await s.commit()

    await asyncio.gather(*(write(n) for n in range(10)))

    async with sessionmaker() as s:
        versions = (await s.execute(
            select(ContextEntryRow.version).where(ContextEntryRow.run_id == run_id).order_by(ContextEntryRow.version)
        )).scalars().all()
    assert versions == list(range(1, 11))


async def test_deleting_run_cascades(session):
    runs = RunRepository(session)
    run = await runs.create_run(_plan())
    await runs.append_event(run.id, "RUN_CREATED")
    await runs.put_context(run.id, "k", {"v": 1})
    await session.commit()
    await session.delete(run)
    await session.commit()
    for model in (RunTaskRow, ExecutionEventRow, ContextEntryRow):
        assert (await session.execute(select(func.count()).select_from(model))).scalar_one() == 0


async def test_unknown_run_raises_not_found(session):
    with pytest.raises(EAOSError) as exc:
        await RunRepository(session).require_run(uuid.uuid4())
    assert exc.value.code == ErrorCode.NOT_FOUND
