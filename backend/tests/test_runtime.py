"""v1 runtime (RunManager) against real Postgres: lifecycle, concurrency, retry, timeout, cancel, BLOCKED."""
from __future__ import annotations

import asyncio
import random
import uuid

import pytest
from sqlalchemy import select

from app.agents.base import BaseAgent
from app.compiler.plan_compiler import compile_plan
from app.contracts.agent import AgentResult, RetryPolicy
from app.contracts.enums import RunState, TaskState
from app.contracts.plan import PlanSpec
from app.core.errors import EAOSError, ErrorCode
from app.db.models import ExecutionEventRow, RunRow
from app.db.repositories import RunRepository
from app.registry.catalog import AgentCatalog
from app.runtime.run_manager import RunManager, backoff_delay

pytestmark = pytest.mark.db

FAST_RETRY = RetryPolicy(max_attempts=3, base_delay_s=0.01, max_delay_s=0.05)


class Echo(BaseAgent):
    def __init__(self, key="t-echo", caps=("echo",), **kw):
        super().__init__(key, key, "returns its input", list(caps), retry_policy=FAST_RETRY, **kw)

    async def execute(self, *a):
        return {}

    async def run(self, ctx):
        await asyncio.sleep(ctx.inputs.get("sleep", 0))
        return AgentResult.ok({"value": ctx.inputs.get("x"), "task": ctx.task_key})


class Probe(BaseAgent):
    """Measures how many attempts really overlap in time."""
    live = 0
    peak = 0

    def __init__(self, key="t-probe", max_concurrency=8):
        super().__init__(key, key, "d", ["probe"], max_concurrency=max_concurrency, retry_policy=FAST_RETRY)

    async def execute(self, *a):
        return {}

    async def run(self, ctx):
        Probe.live += 1
        Probe.peak = max(Probe.peak, Probe.live)
        try:
            await asyncio.sleep(0.15)
        finally:
            Probe.live -= 1
        return AgentResult.ok({"ok": True})


class Flaky(BaseAgent):
    """Fails (retryably) a configured number of times per task, then succeeds."""
    failures: dict[str, int] = {}

    def __init__(self):
        super().__init__("t-flaky", "flaky", "d", ["flaky"], retry_policy=FAST_RETRY)

    async def execute(self, *a):
        return {}

    async def run(self, ctx):
        left = Flaky.failures.get(ctx.task_key, 0)
        if left:
            Flaky.failures[ctx.task_key] = left - 1
            return AgentResult.fail(ErrorCode.PROVIDER_UNAVAILABLE, "transient")
        return AgentResult.ok({"attempt": ctx.attempt_no})


class Crash(BaseAgent):
    def __init__(self):
        super().__init__("t-crash", "crash", "d", ["crash"], retry_policy=FAST_RETRY)

    async def execute(self, *a):
        return {}

    async def run(self, ctx):
        raise RuntimeError("kaboom")


class Refuse(BaseAgent):
    def __init__(self):
        super().__init__("t-refuse", "refuse", "d", ["refuse"], retry_policy=FAST_RETRY)

    async def execute(self, *a):
        return {}

    async def run(self, ctx):
        return AgentResult.fail(ErrorCode.INVALID_INPUT, "bad input")  # not retryable by default


class Slow(BaseAgent):
    def __init__(self):
        super().__init__("t-slow", "slow", "d", ["slow"], retry_policy=FAST_RETRY, timeout_s=30)

    async def execute(self, *a):
        return {}

    async def run(self, ctx):
        await asyncio.sleep(10)
        return AgentResult.ok({"done": True})


class Strict(BaseAgent):
    def __init__(self):
        super().__init__("t-strict", "strict", "d", ["strict"], retry_policy=FAST_RETRY,
                         output_schema={"type": "object", "required": ["answer"]})

    async def execute(self, *a):
        return {}

    async def run(self, ctx):
        return AgentResult.ok({"wrong": 1})


class Sneaky(BaseAgent):
    def __init__(self):
        super().__init__("t-sneaky", "sneaky", "d", ["sneaky"], retry_policy=FAST_RETRY, permitted_tools=("python_calc",))

    async def execute(self, *a):
        return {}

    async def run(self, ctx):
        ctx.tools.call("file_tool", "load_csv_data", csv_content="a\n1")
        return AgentResult.ok({})


class Legacy(BaseAgent):  # only implements the legacy execute()
    def __init__(self):
        super().__init__("t-legacy", "legacy", "d", ["legacy_only"])

    async def execute(self, *a):
        return {}


ALL = [Echo, Probe, Flaky, Crash, Refuse, Slow, Strict, Sneaky, Legacy]


@pytest.fixture
async def manager(sessionmaker):
    catalog = AgentCatalog(["python_calc", "file_tool"])
    for cls in ALL:
        catalog.add(cls())
    async with sessionmaker() as s:
        await catalog.sync_to_db(s)
        await s.commit()
    Probe.live = Probe.peak = 0
    Flaky.failures = {}
    mgr = RunManager(catalog, sessionmaker=lambda: sessionmaker, rng=random.Random(7))
    yield mgr
    await mgr.shutdown()


def plan(*tasks: dict) -> PlanSpec:
    return PlanSpec(objective="test", planner="manual", tasks=[
        {"title": t["key"], "required_capabilities": t.pop("caps", ["echo"]), **t} for t in tasks])


async def run_to_end(mgr: RunManager, p: PlanSpec, **kw) -> uuid.UUID:
    run = await mgr.submit(p, **kw)
    await mgr.wait(run.id, timeout=20)
    return run.id


async def load(sessionmaker, run_id):
    async with sessionmaker() as s:
        run = await RunRepository(s).require_run(run_id)
        tasks = {t.task_key: t for t in run.tasks}
        events = (await s.execute(select(ExecutionEventRow.event_type).where(
            ExecutionEventRow.run_id == run_id).order_by(ExecutionEventRow.seq))).scalars().all()
        return run, tasks, list(events)


async def attempts(sessionmaker, run_id, key):
    async with sessionmaker() as s:
        repo = RunRepository(s)
        return [(a.attempt_no, a.state) for a in await repo.attempts_for_task(await repo.get_task(run_id, key))]


# ------------------------------------------------------------------ happy path
async def test_dependency_chain_passes_declared_inputs(manager, sessionmaker):
    rid = await run_to_end(manager, plan(
        {"key": "a", "inputs": {"x": 41}},
        {"key": "b", "depends_on": ["a"], "inputs": {"x": {"ref": "a.value"}}},
    ))
    run, tasks, events = await load(sessionmaker, rid)
    assert run.state == RunState.SUCCEEDED and run.started_at and run.finished_at
    assert tasks["b"].output == {"value": 41, "task": "b"}
    assert tasks["a"].finished_at <= tasks["b"].started_at
    assert events[:2] == ["RUN_CREATED", "RUN_STARTED"] and events[-1] == "RUN_FINISHED"
    assert events.count("TASK_SUCCEEDED") == 2 and events.count("AGENT_SELECTED") == 2
    async with sessionmaker() as s:
        repo = RunRepository(s)
        assert await repo.context_snapshot(rid) == {"a": {"value": 41, "task": "a"}, "b": {"value": 41, "task": "b"}}
        sel = await repo.selections_for_run(rid)
        assert [r["agent_key"] for r in sel[0].ranked] == ["t-echo"]
    assert await attempts(sessionmaker, rid, "b") == [(1, TaskState.SUCCEEDED)]


@pytest.mark.parametrize("max_parallel,expected_peak", [(1, 1), (2, 2), (4, 4)])
async def test_independent_tasks_really_run_in_parallel_up_to_limit(manager, sessionmaker, max_parallel, expected_peak):
    tasks = [{"key": f"p{i}", "caps": ["probe"]} for i in range(4)]
    rid = await run_to_end(manager, plan(*tasks), max_parallel=max_parallel)
    assert (await load(sessionmaker, rid))[0].state == RunState.SUCCEEDED
    assert Probe.peak == expected_peak  # measured overlap, not a claim


async def test_agent_max_concurrency_is_enforced(sessionmaker):
    catalog = AgentCatalog()
    catalog.add(Probe("t-probe-single", max_concurrency=1))
    async with sessionmaker() as s:
        await catalog.sync_to_db(s)
        await s.commit()
    Probe.live = Probe.peak = 0
    mgr = RunManager(catalog, sessionmaker=lambda: sessionmaker)
    await run_to_end(mgr, plan(*[{"key": f"p{i}", "caps": ["probe"]} for i in range(3)]), max_parallel=3)
    assert Probe.peak == 1


async def test_concurrent_runs_do_not_share_context(manager, sessionmaker):
    """Regression for the audit bug: two runs with identical task keys must not see each other's data."""
    p1 = plan({"key": "a", "inputs": {"x": "run-one", "sleep": 0.05}}, {"key": "b", "depends_on": ["a"], "inputs": {"x": {"ref": "a.value"}}})
    p2 = plan({"key": "a", "inputs": {"x": "run-two"}}, {"key": "b", "depends_on": ["a"], "inputs": {"x": {"ref": "a.value"}}})
    r1, r2 = await asyncio.gather(manager.submit(p1), manager.submit(p2))
    await asyncio.gather(manager.wait(r1.id, 20), manager.wait(r2.id, 20))
    assert (await load(sessionmaker, r1.id))[1]["b"].output["value"] == "run-one"
    assert (await load(sessionmaker, r2.id))[1]["b"].output["value"] == "run-two"


# ---------------------------------------------------------------- failures
async def test_retry_then_success_records_every_attempt(manager, sessionmaker):
    Flaky.failures = {"f": 2}
    rid = await run_to_end(manager, plan({"key": "f", "caps": ["flaky"]}))
    run, tasks, events = await load(sessionmaker, rid)
    assert run.state == RunState.SUCCEEDED
    assert tasks["f"].output == {"attempt": 3} and tasks["f"].attempt_count == 3
    assert await attempts(sessionmaker, rid, "f") == [(1, TaskState.FAILED), (2, TaskState.FAILED), (3, TaskState.SUCCEEDED)]
    assert events.count("TASK_RETRYING") == 2


async def test_exhausted_retries_fail_task_and_block_dependents_transitively(manager, sessionmaker):
    rid = await run_to_end(manager, plan(
        {"key": "a", "caps": ["crash"], "retry": {"max_attempts": 2, "base_delay_s": 0.01, "max_delay_s": 0.01}},
        {"key": "b", "depends_on": ["a"]},
        {"key": "c", "depends_on": ["b"]},
        {"key": "side"},
    ))
    run, tasks, _ = await load(sessionmaker, rid)
    assert run.state == RunState.FAILED
    assert tasks["a"].state == TaskState.FAILED
    assert tasks["a"].error["code"] == "AGENT_ERROR" and "kaboom" in tasks["a"].error["message"]
    assert await attempts(sessionmaker, rid, "a") == [(1, TaskState.FAILED), (2, TaskState.FAILED)]
    assert tasks["b"].state == tasks["c"].state == TaskState.BLOCKED
    assert tasks["c"].error["upstream"] == "a" and tasks["b"].attempt_count == 0
    assert tasks["side"].state == TaskState.SUCCEEDED  # unrelated branch still runs
    assert run.error["tasks"] == {"a": "FAILED", "b": "BLOCKED", "c": "BLOCKED"}


async def test_non_retryable_failure_is_not_retried(manager, sessionmaker):
    rid = await run_to_end(manager, plan({"key": "r", "caps": ["refuse"]}))
    _, tasks, events = await load(sessionmaker, rid)
    assert tasks["r"].state == TaskState.FAILED and tasks["r"].error["retryable"] is False
    assert await attempts(sessionmaker, rid, "r") == [(1, TaskState.FAILED)]
    assert "TASK_RETRYING" not in events


async def test_timeout_is_retried_then_task_timed_out(manager, sessionmaker):
    rid = await run_to_end(manager, plan({"key": "s", "caps": ["slow"], "timeout_s": 0.05,
                                          "retry": {"max_attempts": 2, "base_delay_s": 0.01, "max_delay_s": 0.01}}))
    run, tasks, _ = await load(sessionmaker, rid)
    assert run.state == RunState.FAILED and tasks["s"].state == TaskState.TIMED_OUT
    assert tasks["s"].error["code"] == "TIMEOUT"
    assert await attempts(sessionmaker, rid, "s") == [(1, TaskState.TIMED_OUT), (2, TaskState.TIMED_OUT)]


async def test_optional_task_failure_gives_partial_success(manager, sessionmaker):
    rid = await run_to_end(manager, plan({"key": "ok"}, {"key": "extra", "caps": ["refuse"], "optional": True}))
    run, _, _ = await load(sessionmaker, rid)
    assert run.state == RunState.PARTIALLY_SUCCEEDED and run.error["tasks"] == {"extra": "FAILED"}


async def test_unroutable_task_fails_with_reasons_never_routed_elsewhere(manager, sessionmaker):
    rid = await run_to_end(manager, plan({"key": "q", "caps": ["quantum_teleportation"]},
                                         {"key": "l", "caps": ["legacy_only"]}))
    _, tasks, _ = await load(sessionmaker, rid)
    assert tasks["q"].error["code"] == "NO_ELIGIBLE_AGENT" and tasks["q"].attempt_count == 0
    assert tasks["l"].error["rejected"] == [{"agent_key": "t-legacy",
                                             "reason": "not ported to the v1 task-context interface"}]
    async with sessionmaker() as s:
        decisions = await RunRepository(s).selections_for_run(rid)
    assert len(decisions) == 2 and all(d.chosen_agent_id is None for d in decisions)


async def test_disabled_agent_is_rejected(manager, sessionmaker):
    async with sessionmaker() as s:
        from app.db.repositories import AgentRepository
        (await AgentRepository(s).require("t-echo")).enabled = False
        await s.commit()
    rid = await run_to_end(manager, plan({"key": "a"}))
    _, tasks, _ = await load(sessionmaker, rid)
    assert tasks["a"].error["rejected"] == [{"agent_key": "t-echo", "reason": "disabled"}]


async def test_missing_upstream_field_is_invalid_input(manager, sessionmaker):
    rid = await run_to_end(manager, plan({"key": "a"}, {"key": "b", "depends_on": ["a"], "inputs": {"x": {"ref": "a.nope"}}}))
    _, tasks, _ = await load(sessionmaker, rid)
    assert tasks["b"].state == TaskState.FAILED and tasks["b"].error["code"] == "INVALID_INPUT"


async def test_output_schema_violation_fails_without_retry(manager, sessionmaker):
    rid = await run_to_end(manager, plan({"key": "s", "caps": ["strict"]}))
    _, tasks, _ = await load(sessionmaker, rid)
    assert tasks["s"].error["code"] == "OUTPUT_VALIDATION_FAILED" and tasks["s"].output is None
    assert await attempts(sessionmaker, rid, "s") == [(1, TaskState.FAILED)]


async def test_tool_outside_contract_is_refused(manager, sessionmaker):
    rid = await run_to_end(manager, plan({"key": "s", "caps": ["sneaky"]}))
    _, tasks, _ = await load(sessionmaker, rid)
    assert tasks["s"].error["code"] == "TOOL_NOT_PERMITTED"
    assert len(await attempts(sessionmaker, rid, "s")) == 1


# ------------------------------------------------------------ cancellation
async def test_cancel_running_run(manager, sessionmaker):
    run = await manager.submit(plan({"key": "s", "caps": ["slow"]}, {"key": "after", "depends_on": ["s"]}))
    for _ in range(200):
        _, tasks, _ = await load(sessionmaker, run.id)
        if tasks["s"].state == TaskState.RUNNING:
            break
        await asyncio.sleep(0.02)
    await manager.cancel(run.id)
    final, tasks, events = await load(sessionmaker, run.id)
    assert final.state == RunState.CANCELLED
    assert tasks["s"].state == TaskState.CANCELLED and tasks["after"].state == TaskState.CANCELLED
    assert await attempts(sessionmaker, run.id, "s") == [(1, TaskState.CANCELLED)]
    assert events[-1] == "RUN_FINISHED"
    with pytest.raises(EAOSError) as exc:
        await manager.cancel(run.id)
    assert exc.value.code == ErrorCode.CONFLICT


async def test_cancel_during_retry_backoff(manager, sessionmaker):
    Flaky.failures = {"f": 5}
    run = await manager.submit(plan({"key": "f", "caps": ["flaky"],
                                     "retry": {"max_attempts": 5, "base_delay_s": 5, "max_delay_s": 5}}))
    for _ in range(200):
        _, tasks, _ = await load(sessionmaker, run.id)
        if tasks["f"].state == TaskState.RETRYING:
            break
        await asyncio.sleep(0.02)
    await manager.cancel(run.id)
    final, tasks, _ = await load(sessionmaker, run.id)
    assert final.state == RunState.CANCELLED and tasks["f"].state == TaskState.CANCELLED
    assert tasks["f"].attempt_count == 1


# ------------------------------------------------------- validation/recovery
async def test_cyclic_plan_is_rejected_before_a_run_exists(manager, sessionmaker):
    cyclic = plan({"key": "a", "depends_on": ["b"]}, {"key": "b", "depends_on": ["a"]})
    with pytest.raises(EAOSError) as exc:
        await manager.submit(cyclic)
    assert exc.value.code == ErrorCode.INVALID_PLAN
    async with sessionmaker() as s:
        assert (await s.execute(select(RunRow))).first() is None


async def test_interrupted_run_is_marked_failed_on_recovery(manager, sessionmaker):
    async with sessionmaker() as s:
        repo = RunRepository(s)
        run = await repo.create_run(plan({"key": "a"}, {"key": "b", "depends_on": ["a"]}))
        await repo.set_run_state(run.id, RunState.RUNNING)
        a = await repo.get_task(run.id, "a")
        await repo.transition_task(a, TaskState.READY)
        await repo.transition_task(a, TaskState.RUNNING)
        await repo.start_attempt(a, agent_id=None, agent_key="t-echo")
        await s.commit()
        rid = run.id
    assert await manager.recover_interrupted() == [rid]
    run, tasks, _ = await load(sessionmaker, rid)
    assert run.state == RunState.FAILED and "not resumed" in run.error["message"]
    assert tasks["a"].state == TaskState.FAILED and tasks["b"].state == TaskState.CANCELLED
    assert await attempts(sessionmaker, rid, "a") == [(1, TaskState.FAILED)]


# ----------------------------------------------------------- pure functions
def test_backoff_is_exponential_capped_and_jittered():
    policy = RetryPolicy(base_delay_s=0.5, max_delay_s=3, jitter=False)
    rng = random.Random(1)
    assert [backoff_delay(policy, n, rng) for n in (1, 2, 3, 4, 5)] == [0.5, 1.0, 2.0, 3, 3]
    jittered = RetryPolicy(base_delay_s=1, max_delay_s=8)
    for n, full in ((1, 1), (2, 2), (3, 4)):
        d = backoff_delay(jittered, n, rng)
        assert full / 2 <= d <= full


def test_compile_plan_orders_and_finds_downstream():
    compiled = compile_plan(plan({"key": "a"}, {"key": "b", "depends_on": ["a"]},
                                 {"key": "c", "depends_on": ["a"]}, {"key": "d", "depends_on": ["b", "c"]}))
    assert compiled.order == ("a", "b", "c", "d")
    assert compiled.downstream("a") == ["b", "c", "d"] and compiled.downstream("d") == []
