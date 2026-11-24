"""Stage 5: history-derived metrics, weighted ranking, persisted explanations, preview API."""
from __future__ import annotations

import asyncio
import random
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import create_async_engine

from app.agents.base import BaseAgent
from app.contracts.agent import AgentResult, RetryPolicy
from app.contracts.enums import AgentStatus, RunState, TaskState
from app.contracts.plan import PlanSpec
from app.contracts.selection import SelectionWeights
from app.core.errors import ErrorCode
from app.db.models import SelectionDecisionRow
from app.db.repositories import RunRepository
from app.main import app
from app.registry.catalog import AgentCatalog
from app.runtime.run_manager import RunManager
from app.selection.metrics import AgentMetrics, summarise
from app.selection.selector import rank

EVEN = SelectionWeights(capability=0.25, reliability=0.25, availability=0.25, performance=0.25)
ONE_TRY = RetryPolicy(max_attempts=1)


# ------------------------------------------------------------- metrics (pure)
def _m(successes=0, failures=0, p50=None):
    rows = [(TaskState.SUCCEEDED, None, p50 or 10.0)] * successes + [(TaskState.FAILED, {"code": "AGENT_ERROR"}, 5.0)] * failures
    return summarise(rows, window=50, alpha=2, beta=2) if rows else AgentMetrics(0, 0, 0, 0, 0.5, None, 50, (2, 2))


def test_no_history_is_neutral_and_evidence_moves_it():
    assert summarise([], window=50, alpha=2, beta=2).reliability == 0.5
    assert summarise([(TaskState.SUCCEEDED, None, 12.0)], window=50, alpha=2, beta=2).reliability == 0.6
    assert summarise([(TaskState.FAILED, {"code": "AGENT_ERROR"}, 3.0)], window=50, alpha=2, beta=2).reliability == 0.4


def test_metrics_exclude_attempts_that_do_not_reflect_on_the_agent():
    rows = [
        (TaskState.SUCCEEDED, None, 10.0),
        (TaskState.SUCCEEDED, None, 30.0),
        (TaskState.FAILED, {"code": "INVALID_INPUT"}, 1.0),  # caller's fault
        (TaskState.FAILED, {"code": "INTERNAL"}, 1.0),  # platform's fault
        (TaskState.TIMED_OUT, {"code": "TIMEOUT"}, 900.0),
        (TaskState.FAILED, {"code": "AGENT_ERROR"}, 2.0),
    ]
    m = summarise(rows, window=50, alpha=2, beta=2)
    assert (m.samples, m.successes, m.failures, m.timeouts) == (4, 2, 1, 1)
    assert m.reliability == round(4 / 8, 6)
    assert m.p50_ms == 20.0  # median of successful durations only


def test_metrics_window_keeps_newest():
    rows = [(TaskState.FAILED, {"code": "AGENT_ERROR"}, 1.0)] * 3 + [(TaskState.SUCCEEDED, None, 1.0)] * 10
    assert summarise(rows, window=3, alpha=2, beta=2).successes == 0


# ------------------------------------------------------------- ranking (pure)
def _row(key, caps, *, max_concurrency=4, status=AgentStatus.ONLINE, cost=0.0):
    return SimpleNamespace(agent_key=key, capabilities=[SimpleNamespace(capability=c) for c in caps],
                           max_concurrency=max_concurrency, status=status, cost_hint=cost)


def _order(cands, req=("a",), weights=EVEN):
    return [c["agent_key"] for c in rank(cands, list(req), weights)]


def test_specialist_beats_generalist_with_equal_history():
    assert _order([(_row("general", ["a", "b", "c", "d"]), _m(), 0), (_row("special", ["a"]), _m(), 0)]) == \
        ["special", "general"]


def test_reliable_history_beats_unreliable():
    assert _order([(_row("x", ["a"]), _m(failures=5), 0), (_row("y", ["a"]), _m(successes=5), 0)]) == ["y", "x"]


def test_faster_agent_scores_higher_on_performance():
    ranked = rank([(_row("slow", ["a"]), _m(successes=3, p50=300.0), 0),
                   (_row("fast", ["a"]), _m(successes=3, p50=100.0), 0)], ["a"], EVEN)
    assert ranked[0]["agent_key"] == "fast"
    feats = {c["agent_key"]: c["features"]["performance"] for c in ranked}
    assert feats["fast"] == round(200 / 300, 6) and feats["slow"] == round(200 / 500, 6)  # ref = median 200


def test_no_latency_history_is_neutral():
    ranked = rank([(_row("new", ["a"]), _m(), 0)], ["a"], EVEN)
    assert ranked[0]["features"]["performance"] == 0.5
    assert ranked[0]["evidence"]["latency_history"] is False


def test_load_and_degraded_status_reduce_availability():
    ranked = {c["agent_key"]: c for c in rank([
        (_row("busy", ["a"], max_concurrency=2), _m(), 1),
        (_row("full", ["a"], max_concurrency=2), _m(), 2),
        (_row("degraded", ["a"], status=AgentStatus.DEGRADED), _m(), 0),
        (_row("idle", ["a"]), _m(), 0)], ["a"], EVEN)}
    assert [ranked[k]["features"]["availability"] for k in ("idle", "busy", "full", "degraded")] == [1.0, 0.5, 0.0, 0.5]
    assert ranked["idle"]["rank"] == 1 and ranked["full"]["rank"] == 4


def test_ties_break_on_cost_then_key_and_contributions_explain_score():
    ranked = rank([(_row("b", ["a"]), _m(), 0), (_row("a", ["a"], cost=1.0), _m(), 0), (_row("c", ["a"]), _m(), 0)],
                  ["a"], EVEN)
    assert [c["agent_key"] for c in ranked] == ["b", "c", "a"]
    for c in ranked:
        assert abs(sum(c["contributions"].values()) - c["score"]) < 1e-5


def test_weights_change_the_outcome():
    cands = [(_row("special_slow", ["a"]), _m(successes=3, p50=900.0), 0),
             (_row("general_fast", ["a", "b", "c"]), _m(successes=3, p50=10.0), 0)]
    cap_heavy = SelectionWeights(capability=0.7, reliability=0.1, availability=0.1, performance=0.1)
    perf_heavy = SelectionWeights(capability=0.1, reliability=0.1, availability=0.1, performance=0.7)
    assert _order(cands, weights=cap_heavy)[0] == "special_slow"
    assert _order(cands, weights=perf_heavy)[0] == "general_fast"


def test_weights_must_sum_to_one():
    with pytest.raises(ValidationError):
        SelectionWeights(capability=0.5, reliability=0.5, availability=0.5, performance=0.0)


# -------------------------------------------------------------- with history
class _Worker(BaseAgent):
    def __init__(self, key, fails: bool):
        super().__init__(key, key, "d", ["work"], retry_policy=ONE_TRY)
        self.fails = fails

    async def execute(self, *a):
        return {}

    async def run(self, ctx):
        if self.fails:
            return AgentResult.fail(ErrorCode.AGENT_ERROR, "always fails")
        return AgentResult.ok({"by": self.id})


def _plan():
    return PlanSpec(objective="t", planner="manual",
                    tasks=[{"key": "w", "title": "w", "required_capabilities": ["work"]}])


@pytest.mark.db
async def test_failure_history_reroutes_future_tasks(sessionmaker):
    catalog = AgentCatalog()
    catalog.add(_Worker("t-a-flaky", fails=True))
    catalog.add(_Worker("t-b-steady", fails=False))
    async with sessionmaker() as s:
        await catalog.sync_to_db(s)
        await s.commit()
    mgr = RunManager(catalog, sessionmaker=lambda: sessionmaker, rng=random.Random(1))

    first = await mgr.submit(_plan())
    await mgr.wait(first.id, 10)
    second = await mgr.submit(_plan())
    await mgr.wait(second.id, 10)

    async with sessionmaker() as s:
        repo = RunRepository(s)
        assert (await repo.require_run(first.id)).state == RunState.FAILED
        assert (await repo.require_run(second.id)).state == RunState.SUCCEEDED
        d1, = await repo.selections_for_run(first.id)
        d2, = await repo.selections_for_run(second.id)
    # run 1: no history, identical features -> tie broken by key
    assert [c["agent_key"] for c in d1.ranked] == ["t-a-flaky", "t-b-steady"]
    assert d1.ranked[0]["score"] == d1.ranked[1]["score"]
    # run 2: t-a-flaky's recorded failure lowers its reliability to 2/5 -> rerouted
    by_key = {c["agent_key"]: c for c in d2.ranked}
    assert d2.ranked[0]["agent_key"] == "t-b-steady"
    assert by_key["t-a-flaky"]["features"]["reliability"] == 0.4
    assert by_key["t-a-flaky"]["evidence"]["failures"] == 1
    assert d2.weights["strategy"] == "weighted_v1" and d2.weights["capability"] == 0.40


@pytest.mark.db
async def test_per_run_weights_are_used_and_recorded(sessionmaker):
    catalog = AgentCatalog()
    catalog.add(_Worker("t-only", fails=False))
    async with sessionmaker() as s:
        await catalog.sync_to_db(s)
        await s.commit()
    mgr = RunManager(catalog, sessionmaker=lambda: sessionmaker)
    run = await mgr.submit(_plan(), weights=EVEN)
    await mgr.wait(run.id, 10)
    async with sessionmaker() as s:
        repo = RunRepository(s)
        assert (await repo.require_run(run.id)).options["weights"]["capability"] == 0.25
        d, = await repo.selections_for_run(run.id)
    assert d.weights["capability"] == 0.25 and d.ranked[0]["contributions"]["capability"] == 0.25


# ------------------------------------------------------------------- API
@pytest.fixture
def client(db_engine):
    with TestClient(app) as c:
        yield c


@pytest.mark.db
def test_preview_explains_without_persisting(client, test_db_url):
    body = client.post("/api/v1/selection/preview", json={"required_capabilities": ["dataset_analysis"]}).json()
    assert body["chosen"] == "agent-data-analyst"
    top = body["ranked"][0]
    assert set(top["features"]) == {"capability", "reliability", "availability", "performance"}
    assert top["evidence"]["samples"] == 0 and top["features"]["reliability"] == 0.5

    legacy = client.post("/api/v1/selection/preview", json={"required_capabilities": ["statistical_analysis"]}).json()
    assert legacy["chosen"] is None and legacy["ranked"] == []
    assert legacy["rejected"] == [
        {"agent_key": "agent-anomaly-detector", "reason": "not ported to the v1 task-context interface"},
        {"agent_key": "agent-statistical-analyst", "reason": "not ported to the v1 task-context interface"}]

    async def _decisions():
        engine = create_async_engine(test_db_url)
        try:
            async with engine.connect() as conn:
                return (await conn.execute(select(func.count()).select_from(SelectionDecisionRow))).scalar_one()
        finally:
            await engine.dispose()
    assert asyncio.run(_decisions()) == 0  # preview never persists

    bad = {"required_capabilities": ["x"], "weights": {"capability": 1, "reliability": 1, "availability": 0, "performance": 0}}
    assert client.post("/api/v1/selection/preview", json=bad).status_code == 422
    assert client.post("/api/v1/selection/preview", json={"required_capabilities": []}).status_code == 422


@pytest.mark.db
def test_agent_metrics_reflect_executed_runs(client):
    before = client.get("/api/v1/agents/agent-data-analyst/metrics").json()
    assert before["samples"] == 0 and before["reliability"] == 0.5 and before["p50_ms"] is None

    run_id = client.post("/api/v1/runs", json={
        "plan": {"objective": "p", "planner": "manual",
                 "tasks": [{"key": "p", "title": "p", "required_capabilities": ["dataset_analysis"]}]},
        "dataset_csv": "a,b\n1,2\n3,4\n"}).json()["id"]
    import time
    for _ in range(200):
        if not client.get(f"/api/v1/runs/{run_id}").json()["active"]:
            break
        time.sleep(0.05)
    after = client.get("/api/v1/agents/agent-data-analyst/metrics").json()
    assert after["samples"] == 1 and after["successes"] == 1 and after["reliability"] == 0.6
    assert after["p50_ms"] > 0
    assert client.get("/api/v1/agents/ghost/metrics").status_code == 404
