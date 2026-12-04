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


async def test_missing_dependency_implied_by_an_input_ref_is_added_and_reported():
    """Evaluation finding (D-30): the model referenced an upstream output but left it out of depends_on."""
    forgot = draft({"key": "profile"}, {"key": "again", "required_capabilities": ["data_profiling"],
                                        "input_refs": {"prev": "profile.rows"}})
    out = await plan_objective("profile it", CSV, mode="llm", view=VIEW, gateway=StubGateway(forgot))
    assert len(out.attempts) == 1 and out.plan.tasks[1].depends_on == ["profile"]
    assert out.attempts[0]["corrections"] == ["task 'again': added dependency on 'profile' (input 'prev' refers to it)"]


async def test_invented_literal_inputs_are_dropped_but_artifacts_and_stated_values_kept():
    """Evaluation finding (D-30): the model invented policy values (a boolean, a narrowed role list)."""
    reply = draft({"key": "p", "input_values": {"csv": "data.csv", "n": 30, "prev": True}},
                  {"key": "q", "required_capabilities": ["data_profiling"], "depends_on": ["p"],
                   "input_values": {"n": ["admin", "root"]}})
    out = await plan_objective("profile data.csv using the last 30 rows", CSV, mode="llm", view=VIEW,
                               gateway=StubGateway(reply), artifacts={"data.csv": CSV})
    p, q = out.plan.tasks
    assert p.inputs == {"csv": "data.csv", "n": 30} and q.inputs == {}
    notes = out.attempts[0]["corrections"]
    assert len(notes) == 2 and all("dropped input" in n for n in notes)


async def test_whole_task_references_mean_its_findings_and_single_values_are_coerced():
    """Evaluation findings (D-30): a task key passed as a value or a dot-less ref; a string where a list or
    number is expected."""
    out_schema = {"type": "object", "properties": {"findings": {"type": "object"}}}
    in_schema = {"type": "object", "properties": {"tests": {}, "prior": {}, "sources": {"type": "array"},
                                                  "limit": {"type": "integer"}}}
    view = CapabilityView((AgentView("a", "A.", frozenset({"x"}), True, output_schema=out_schema,
                                     input_schema=in_schema),))
    reply = {"rationale": "r", "tasks": [
        {"key": "t1", "title": "t1", "required_capabilities": ["x"],
         "input_values": {"sources": "req.txt", "limit": "5"}},
        {"key": "gate", "title": "g", "required_capabilities": ["x"], "input_values": {"tests": "t1"},
         "input_refs": {"prior": "t1"}}]}
    out = await plan_objective("check req.txt, limit 5", None, mode="llm", view=view,
                               gateway=StubGateway(reply), artifacts={"req.txt": "x==1"})
    t1, gate = out.plan.tasks
    assert t1.inputs == {"sources": ["req.txt"], "limit": 5}
    assert {k: v.ref for k, v in gate.inputs.items()} == {"tests": "t1.findings", "prior": "t1.findings"}
    assert gate.depends_on == ["t1"] and len(out.attempts) == 1 and len(out.attempts[0]["corrections"]) == 5


async def test_a_file_name_in_an_input_that_does_not_take_a_file_is_dropped():
    """Live finding (D-36): the model set the access reviewer's ``as_of`` date to 'iam_users.csv'."""
    in_schema = {"type": "object", "properties": {
        "source": {"type": "string", "x-eaos-artifact": True}, "as_of": {"type": "string"}}}
    view = CapabilityView((AgentView("a", "A.", frozenset({"access_review"}), True, input_schema=in_schema),))
    reply = {"rationale": "r", "tasks": [{"key": "acc", "title": "acc", "required_capabilities": ["access_review"],
                                          "input_values": {"source": "iam.csv", "as_of": "iam.csv"}}]}
    out = await plan_objective("review access in iam.csv", None, mode="llm", view=view,
                               gateway=StubGateway(reply), artifacts={"iam.csv": "user,role"})
    assert out.plan.tasks[0].inputs == {"source": "iam.csv"}
    assert any("dropped input 'as_of'" in n for n in out.attempts[0]["corrections"])


def test_a_referenced_output_must_have_a_type_the_input_accepts():
    """Evaluation finding (D-30): a task's findings (an object) wired into a file-name input (a string)."""
    view = CapabilityView((
        AgentView("cost", "Costs.", frozenset({"cost"}), True,
                  output_schema={"type": "object", "properties": {"findings": {"type": "object"},
                                                                  "artifact": {"type": "string"}}}),
        AgentView("cap", "Capacity.", frozenset({"capacity"}), True,
                  input_schema={"type": "object", "properties": {"source": {"type": "string"}}}),
    ))
    def plan(ref):
        return PlanSpec(objective="o", planner="manual", tasks=[
            {"key": "c", "title": "c", "required_capabilities": ["cost"]},
            {"key": "f", "title": "f", "required_capabilities": ["capacity"], "depends_on": ["c"],
             "inputs": {"source": {"ref": ref}}}])
    issues = check_plan(plan("c.findings"), view)
    assert len(issues) == 1 and "expects ['string'] but 'c.findings' is ['object']" in issues[0]
    assert check_plan(plan("c.artifact"), view) == []


def test_file_name_inputs_accept_only_supplied_artifact_names():
    """Evaluation finding (D-31): a task's text summary wired into a file-name input; both are strings."""
    from app.agents.common import ARTIFACT, ARTIFACT_LIST
    view = CapabilityView((
        AgentView("cost", "Costs.", frozenset({"cost"}), True,
                  output_schema={"type": "object", "properties": {"summary": {"type": "string"}}}),
        AgentView("cap", "Capacity.", frozenset({"capacity"}), True,
                  input_schema={"type": "object", "properties": {"source": ARTIFACT, "sources": ARTIFACT_LIST}}),
    ))
    assert view.agents[1].artifact_inputs == {"source", "sources"}
    def plan(inputs):
        return PlanSpec(objective="o", planner="manual", tasks=[
            {"key": "c", "title": "c", "required_capabilities": ["cost"]},
            {"key": "f", "title": "f", "required_capabilities": ["capacity"], "depends_on": ["c"], "inputs": inputs}])
    names = {"billing.csv", "utilization.csv"}
    wired = check_plan(plan({"source": {"ref": "c.summary"}}), view, names)
    assert len(wired) == 1 and "not another task's output 'c.summary'" in wired[0]
    missing = check_plan(plan({"sources": ["utilization.csv", "usage.csv"]}), view, names)
    assert len(missing) == 1 and "['usage.csv'] was not provided" in missing[0]
    assert check_plan(plan({"source": "utilization.csv", "sources": ["billing.csv"]}), view, names) == []
    assert check_plan(plan({"source": "anything.csv"}), view) == []  # names unknown: not checked
    prompt = build_messages("o", None, view, {"utilization.csv": "x"})[0]["content"]
    assert "File-name inputs ('source', 'sources')" in prompt


def test_literal_inputs_are_checked_against_the_agent_input_schema():
    view = CapabilityView((AgentView("reviewer", "Reviews access.", frozenset({"access_review"}), True,
                                     input_schema={"type": "object", "properties": {
                                         "sod_conflicts": {"type": "array"}, "source": {"type": "string"}}}),))
    plan = PlanSpec(objective="o", planner="manual", tasks=[
        {"key": "r", "title": "r", "required_capabilities": ["access_review"],
         "inputs": {"sod_conflicts": True, "source": "iam.csv"}}])
    issues = check_plan(plan, view)
    assert len(issues) == 1 and "'sod_conflicts' = true does not match" in issues[0] and "array" in issues[0]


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
    # no registered agent can chart -> the issue is fed back and the plan is repaired to a runnable one
    assert body["planner_used"] == "llm" and [t["key"] for t in body["plan"]["tasks"]] == ["profile"]
    assert "task 'chart': unknown capability ['visualization']" in body["attempts"][0]["issues"][0]


@pytest.mark.db
def test_run_from_objective_plans_then_executes(api):
    with api(draft({"key": "profile"})) as c:
        res = c.post("/api/v1/runs", json={"objective": "profile the data", "dataset_csv": CSV})
        assert res.status_code == 202
        run_id = res.json()["id"]
        for _ in range(600):  # up to 30 s: this polls, so a loaded machine must not make it flaky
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


def test_vague_request_with_only_a_document_is_summarised():
    """Evaluation finding: the rule planner's one miss (vague wording + only a Markdown document)."""
    from app.planning.workflows import choose_workflow
    assert choose_workflow("Have a look at these files and tell me what matters.", ["document.md"]) == "summary"
    assert choose_workflow("Have a look at these files", ["git_log.txt", "junit.xml"]) == "release"  # not summary
    assert choose_workflow("Have a look at these files", ["data.bin"]) is None


def test_prompt_lists_each_agent_once_not_every_instance():
    """Evaluation finding (run 20261125T102400Z): listing both instances of every agent doubled the prompt."""
    a1 = AgentView("agent-x", "Does X.", frozenset({"x"}), True, input_schema={"type": "object"})
    a2 = AgentView("agent-x-2", "Does X.", frozenset({"x"}), True, input_schema={"type": "object"})
    other = AgentView("agent-y", "Does Y.", frozenset({"y"}), True)
    prompt = build_messages("o", None, CapabilityView((a2, a1, other)))[1]["content"]
    assert prompt.count("Does X.") == 1 and "'agent-x'" in prompt and "agent-x-2" not in prompt
    assert prompt.count("Does Y.") == 1


def _incident_view():
    from app.agents.common import findings_from
    out = {"type": "object", "properties": {"findings": {"type": "object"}}}
    return CapabilityView((
        AgentView("logs", "Logs.", frozenset({"log_pattern_mining"}), True, output_schema=out),
        AgentView("slo", "SLO.", frozenset({"slo_compliance"}), True, output_schema=out),
        AgentView("corr", "Correlates.", frozenset({"change_correlation"}), True, output_schema=out,
                  input_schema={"type": "object", "properties": {
                      "log_findings": findings_from("log_pattern_mining"), "slo_findings": findings_from("slo_compliance")}}),
    ))


async def test_empty_declared_inputs_are_wired_to_the_only_producer():
    """Evaluation finding (D-34): the model planned the right steps but passed no findings to change correlation."""
    reply = {"rationale": "r", "tasks": [
        {"key": "l", "title": "l", "required_capabilities": ["log_pattern_mining"]},
        {"key": "s", "title": "s", "required_capabilities": ["slo_compliance"]},
        {"key": "c", "title": "c", "required_capabilities": ["change_correlation"], "depends_on": ["l"]}]}
    out = await plan_objective("investigate", None, mode="llm", view=_incident_view(), gateway=StubGateway(reply))
    c = out.plan.tasks[2]
    assert {k: v.ref for k, v in c.inputs.items()} == {"log_findings": "l.findings", "slo_findings": "s.findings"}
    assert c.depends_on == ["l", "s"] and len(out.attempts) == 1
    assert sum("was empty; wired" in n for n in out.attempts[0]["corrections"]) == 2


def test_findings_from_the_wrong_kind_of_step_are_rejected():
    """Evaluation finding (D-34): code-quality findings were fed into the release gate's 'tests' input."""
    plan = PlanSpec(objective="o", planner="manual", tasks=[
        {"key": "s", "title": "s", "required_capabilities": ["slo_compliance"]},
        {"key": "c", "title": "c", "required_capabilities": ["change_correlation"], "depends_on": ["s"],
         "inputs": {"log_findings": {"ref": "s.findings"}}}])
    issues = check_plan(plan, _incident_view())
    assert len(issues) == 1 and "expects the findings of a step that does 'log_pattern_mining'" in issues[0]
