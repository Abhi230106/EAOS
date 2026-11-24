"""Stage 7: rule PlanSpec, compiler semantic checks, LLM planner repair + fallback, planning API."""
from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from app.compiler.plan_compiler import AgentView, CapabilityView, check_plan, validate_plan
from app.contracts.plan import PlanSpec
from app.core.errors import EAOSError, ErrorCode
from app.llm.gateway import LLMResult, get_llm_gateway
from app.main import app
from app.planning.llm_planner import build_messages, describe_dataset, plan_objective
from app.planning.rule_planner import rule_planner

CSV = "ts,svc,latency,err\n1,auth,45,0\n2,pay,3500,18\n3,pay,,1\n"

PROFILE_OUT = {"type": "object", "properties": {"rows": {"type": "integer"}, "summary": {"type": "string"},
                                                "statistics": {"type": "object"}}}
VIEW = CapabilityView((
    AgentView("profiler", "Profiles datasets.", frozenset({"dataset_analysis", "data_profiling"}), True,
              output_schema=PROFILE_OUT,
              input_schema={"type": "object", "properties": {"csv": {}, "prev": {}, "n": {}}}),
    AgentView("legacy-anomaly", "Old anomaly agent.", frozenset({"anomaly_detection"}), False),
))


class StubGateway:
    """Scripted stand-in for LLMGateway.generate (dicts are model replies; exceptions are raised)."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls: list[list[dict]] = []

    async def generate(self, messages, *, schema=None, **_):
        self.calls.append(messages)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return LLMResult(text=json.dumps(reply), parsed=schema.model_validate(reply), provider="stub",
                         model="stub-model", attempts=1, tokens_in=10, tokens_out=20, cost_usd=0.0, latency_ms=1.0)


def draft(*tasks, rationale="profile then summarise"):
    return {"rationale": rationale, "tasks": [
        {"title": t["key"], "required_capabilities": ["dataset_analysis"], **t} for t in tasks]}


GOOD = draft({"key": "profile"}, {"key": "profile_again", "required_capabilities": ["data_profiling"],
                                  "depends_on": ["profile"], "input_refs": {"prev": "profile.rows"}})


# ------------------------------------------------------------ rule planner
def test_rule_plan_spec_report_waits_for_every_branch():
    spec = rule_planner.plan_spec("Research SLA benchmarks and detect latency outliers", CSV)
    assert spec.planner == "rule"
    keys = [t.key for t in spec.tasks]
    assert keys[0] == "ingest_profile" and keys[-1] == "report"
    consumed = {d for t in spec.tasks for d in t.depends_on}
    assert [k for k in keys if k not in consumed] == ["report"]  # nothing left dangling


def test_legacy_rule_output_is_unchanged():
    tasks = rule_planner.plan("Analyze the dataset and detect anomalies", CSV)
    assert [t.id for t in tasks][:2] == ["T1", "T2"] and tasks[0].required_capabilities == ["dataset_analysis"]


# ------------------------------------------------------------ compiler checks
def test_check_plan_reports_every_issue_at_once():
    plan = PlanSpec(objective="x", planner="manual", tasks=[
        {"key": "a", "title": "a", "required_capabilities": ["dataset_analysis"], "depends_on": ["c"]},
        {"key": "b", "title": "b", "required_capabilities": ["teleport"]},
        {"key": "c", "title": "c", "required_capabilities": ["anomaly_detection"], "depends_on": ["a"]},
        {"key": "d", "title": "d", "required_capabilities": ["data_profiling"], "depends_on": ["a"],
         "inputs": {"n": {"ref": "a.rowz"}}},
    ])
    issues = check_plan(plan, VIEW)
    assert any("cycle" in i for i in issues)
    assert any("'b': unknown capability ['teleport']" in i for i in issues)
    assert any("'c': no runnable agent" in i for i in issues)
    assert any("'a.rowz'" in i and "do not output it" in i for i in issues)
    with pytest.raises(EAOSError) as exc:
        validate_plan(plan, VIEW)
    assert exc.value.code == ErrorCode.INVALID_PLAN


def test_inputs_and_nested_refs_must_be_declared():
    """Regressions from the live run: invented inputs and unverifiable nested paths are rejected."""
    plan = PlanSpec(objective="x", planner="manual", tasks=[
        {"key": "a", "title": "a", "required_capabilities": ["dataset_analysis"]},
        {"key": "b", "title": "b", "required_capabilities": ["data_profiling"], "depends_on": ["a"],
         "inputs": {"columns": {"ref": "a.rows"}, "n": {"ref": "a.statistics.anomalies"}}}])
    issues = check_plan(plan, VIEW)
    assert len(issues) == 2
    assert any("input 'columns' is not accepted" in i for i in issues)
    assert any("'a.statistics.anomalies'" in i and "cannot be verified" in i for i in issues)


def test_repeated_work_on_the_same_agent_is_flagged():
    """Live regression: the model gave one profiler three differently-titled tasks with identical work."""
    plan = PlanSpec(objective="x", planner="manual", tasks=[
        {"key": "load", "title": "Load", "required_capabilities": ["dataset_analysis"]},
        {"key": "detect_anomalies", "title": "Detect anomalies", "required_capabilities": ["data_profiling"],
         "depends_on": ["load"]}])
    issues = check_plan(plan, VIEW)
    assert issues == ["task 'detect_anomalies' repeats task 'load': same agent(s) ['profiler'] and same "
                      "inputs, so it would produce the same output; merge them"]


def test_check_plan_accepts_valid_plan_and_declared_field():
    plan = PlanSpec(objective="x", planner="manual", tasks=[
        {"key": "a", "title": "a", "required_capabilities": ["dataset_analysis"]},
        {"key": "b", "title": "b", "required_capabilities": ["data_profiling"], "depends_on": ["a"],
         "inputs": {"n": {"ref": "a.rows"}}}])
    assert check_plan(plan, VIEW) == []


def test_prompt_lists_only_runnable_agents_and_computed_dataset_facts():
    assert describe_dataset(CSV) == ("CSV dataset with 3 rows and 4 columns: ['ts', 'svc', 'latency', 'err']. "
                                     "Numeric columns: ['ts', 'latency', 'err'].")
    user = build_messages("find problems", CSV, VIEW)[1]["content"]
    assert "dataset_analysis" in user and "anomaly_detection" not in user
    assert "3500" not in user  # facts about the data, never the rows


# ------------------------------------------------------------ LLM planner
async def test_valid_llm_plan_is_used():
    gw = StubGateway(GOOD)
    out = await plan_objective("profile it", CSV, mode="auto", view=VIEW, gateway=gw)
    assert out.planner_used == "llm" and out.plan.model == "stub-model" and out.plan.planner == "llm"
    assert out.plan.rationale == "profile then summarise" and out.summary()["rationale_kind"] == "model_generated"
    assert len(out.attempts) == 1 and out.attempts[0]["issues"] == []


async def test_invalid_llm_plan_is_repaired_once_with_issues_fed_back():
    bad = draft({"key": "profile"}, {"key": "detect", "required_capabilities": ["anomaly_detection"],
                                     "depends_on": ["profile"]})
    gw = StubGateway(bad, GOOD)
    out = await plan_objective("profile it", CSV, mode="auto", view=VIEW, gateway=gw)
    assert out.planner_used == "llm" and len(out.attempts) == 2
    assert "no runnable agent" in out.attempts[0]["issues"][0]
    feedback = gw.calls[1][-1]["content"]
    assert gw.calls[1][-1]["role"] == "user" and "no runnable agent" in feedback


@pytest.mark.parametrize("bad", [
    draft({"key": "Bad Key"}),  # structural (TaskSpec validation)
    draft({"key": "a", "depends_on": ["b"]}, {"key": "b", "depends_on": ["a"]}),  # cycle
    draft({"key": "a", "required_capabilities": ["mind_reading"]}),  # unknown capability
])
async def test_still_invalid_after_repair_falls_back_to_rule_planner(bad):
    out = await plan_objective("detect anomalies", CSV, mode="auto", view=VIEW, gateway=StubGateway(bad, bad))
    assert out.planner_used == "rule" and out.plan.planner == "rule"
    assert out.fallback_reason.startswith("INVALID_PLAN") and len(out.attempts) == 2
    assert out.warnings  # rule plan for anomalies needs unported agents: shown, not hidden

    with pytest.raises(EAOSError) as exc:  # strict mode never falls back
        await plan_objective("detect anomalies", CSV, mode="llm", view=VIEW, gateway=StubGateway(bad, bad))
    assert exc.value.code == ErrorCode.INVALID_PLAN


async def test_unreachable_model_falls_back_with_reason():
    down = EAOSError(ErrorCode.PROVIDER_UNAVAILABLE, "ollama: ConnectError: refused")
    out = await plan_objective("profile", CSV, mode="auto", view=VIEW, gateway=StubGateway(down))
    assert out.planner_used == "rule" and "ConnectError" in out.fallback_reason
    with pytest.raises(EAOSError):
        await plan_objective("profile", CSV, mode="llm", view=VIEW, gateway=StubGateway(down))


async def test_rule_mode_never_calls_the_model():
    gw = StubGateway()
    out = await plan_objective("profile", CSV, mode="rule", view=VIEW, gateway=gw)
    assert out.planner_used == "rule" and gw.calls == [] and out.fallback_reason is None


# ------------------------------------------------------------ API
@pytest.fixture
def api(db_engine):
    def factory(*replies):
        gw = StubGateway(*replies)
        app.dependency_overrides[get_llm_gateway] = lambda: gw
        return TestClient(app)
    yield factory
    app.dependency_overrides.pop(get_llm_gateway, None)


@pytest.mark.db
def test_plan_endpoint_uses_live_registry(api):
    real = draft({"key": "profile"}, {"key": "chart", "required_capabilities": ["visualization"],
                                      "depends_on": ["profile"]})
    with api(real, draft({"key": "profile"})) as c:
        body = c.post("/api/v1/plans", json={"objective": "profile and detect", "dataset_csv": CSV}).json()
    # visualization exists in the registry but its agent isn't ported -> repaired to a runnable plan
    assert body["planner_used"] == "llm" and [t["key"] for t in body["plan"]["tasks"]] == ["profile"]
    assert "no runnable agent" in body["attempts"][0]["issues"][0]


@pytest.mark.db
def test_run_from_objective_plans_then_executes(api):
    with api(draft({"key": "profile"})) as c:
        res = c.post("/api/v1/runs", json={"objective": "profile the data", "dataset_csv": CSV})
        assert res.status_code == 202
        run_id = res.json()["id"]
        for _ in range(200):
            run = c.get(f"/api/v1/runs/{run_id}").json()
            if not run["active"]:
                break
            time.sleep(0.05)
        events = c.get(f"/api/v1/runs/{run_id}/events").json()
    assert run["planner"] == "llm" and run["state"] == "SUCCEEDED"
    assert run["options"]["planning"]["planner_used"] == "llm"
    assert events[0]["payload"]["planning"]["attempts"][0]["model"] == "stub-model"


@pytest.mark.db
def test_run_request_needs_exactly_one_of_plan_or_objective(api):
    plan = {"objective": "x", "planner": "manual", "tasks": [{"key": "a", "title": "a", "required_capabilities": ["x"]}]}
    with api() as c:
        assert c.post("/api/v1/runs", json={"objective": "x", "plan": plan}).status_code == 422
        assert c.post("/api/v1/runs", json={}).status_code == 422
        rule = c.post("/api/v1/plans", json={"objective": "detect anomalies and chart them", "planner": "rule"}).json()
    assert rule["planner_used"] == "rule" and rule["warnings"]
