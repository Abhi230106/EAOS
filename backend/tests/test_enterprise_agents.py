"""The 15 enterprise agents and the rebuilt summarizer: tools vs planted ground truth, edge cases,
workflow templates, and end-to-end runs of every sample bundle through the real runtime."""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.agents.builtin import builtin_agents
from app.agents.documents import TextSummarizerAgent
from app.contracts.enums import FindingsKind, RunState
from app.core.errors import EAOSError, ErrorCode
from app.llm.gateway import LLMResult
from app.main import app
from app.planning.rule_planner import rule_planner
from app.planning.workflows import choose_workflow
from app.registry.catalog import AgentCatalog
from app.runtime.context import ScopedTools, TaskContext
from app.runtime.run_manager import RunManager, validate_artifacts
from app.tools.delivery_tool import DeliveryTool as D
from app.tools.fabric import tool_fabric
from app.tools.finops_tool import FinOpsTool as F
from app.tools.security_tool import SecurityTool as X
from app.tools.sre_tool import SRETool as S

BUNDLES = Path(__file__).resolve().parents[2] / "samples" / "bundles"


def art(bundle: str, name: str) -> str:
    return (BUNDLES / bundle / name).read_text(encoding="utf-8")


def bundle(name: str) -> tuple[dict, dict[str, str]]:
    d = BUNDLES / name
    meta = json.loads((d / "bundle.json").read_text(encoding="utf-8"))
    return meta, {p.name: p.read_text(encoding="utf-8") for p in d.iterdir() if p.name != "bundle.json"}


# =================================================================== SRE tools
def test_logs_find_the_planted_burst_and_template():
    r = S.analyze_logs(art("production_incident", "app.log"))
    assert r["unparsed_lines"] == 0
    (b,) = r["error_bursts"]
    assert b["service"] == "payments-api" and b["start"].startswith("2026-11-20T10:4")
    assert r["top_error_templates"][0]["template"] == "upstream timeout after <NUM> calling <IP> order=<NUM>"


def test_log_parser_handles_json_lines_and_stack_traces():
    text = ('{"ts": "2026-01-01T00:00:00Z", "level": "error", "service": "api", "msg": "boom 42"}\n'
            "2026-01-01 00:00:01,250 ERROR api: db down after 30s\n  at Pool.get (pool.js:10)\n"
            "garbage line\n")
    r = S.analyze_logs(text)
    assert r["records"] == 2 and r["continuation_lines"] == 1 and r["unparsed_lines"] == 1
    with pytest.raises(ValueError):
        S.analyze_logs("no timestamps here\nat all\n")


def test_slo_breach_onset_and_burn_alerts():
    r = S.slo_report(art("production_incident", "requests.csv"), availability_target=99.9)
    assert r["breached"] == ["payments-api"]
    pay = r["services"]["payments-api"]
    assert pay["error_budget_consumed_pct"] > 100 and pay["incident_onset"] == "2026-11-20T10:40:00Z"
    assert r["services"]["search-api"]["status"] == "healthy"
    with pytest.raises(ValueError):
        S.slo_report("timestamp,service,requests,errors\n2026-01-01T00:00:00Z,a,10,11\n")  # errors > requests


def test_change_correlation_ranks_the_planted_deploy_first():
    r = S.correlate_changes(art("production_incident", "deploys.csv"),
                            [{"service": "payments-api", "onset": "2026-11-20T10:40:00Z"}])
    (inc,) = r["incidents"]
    assert inc["top_candidate"] == "D-1043" and inc["candidates"][0]["strength"] == "strong"
    assert "D-1044" not in [c["change_id"] for c in inc["candidates"]]  # after onset: excluded
    assert "not prove" in r["method"]["caveat"]


# =================================================================== release tools
def test_change_risk_hotspots_are_source_files():
    r = D.change_risk(art("release_readiness", "git_log.txt"))
    assert r["hotspots"][0]["path"] == "payments/charge.py"
    assert all(not h["path"].endswith(".md") for h in r["hotspots"])
    wide = [c for c in r["risky_commits"] if any("wide change" in f for f in c["flags"])]
    assert wide and wide[0]["risk"] == "high"


def test_tests_junit_and_flaky_history():
    j = D.test_report(art("release_readiness", "junit.xml"))
    assert (j["tests"], j["failed"], j["skipped"]) == (10, 2, 1) and j["flaky_tests"] is None
    h = D.test_report(art("release_readiness", "test_history.csv"))
    assert [f["test"] for f in h["flaky_tests"]] == ["test_retry_backoff"]
    with pytest.raises(ValueError):
        D.test_report('<!DOCTYPE x [<!ENTITY a "b">]><testsuite/>')  # entities refused


def test_dependency_audit_with_and_without_advisories():
    manifests = {n: art("release_readiness", n) for n in ("requirements.txt", "package.json")}
    full = X.dependency_audit(manifests, art("release_readiness", "advisories.json"))
    assert full["by_severity"] == {"HIGH": 1, "CRITICAL": 1}
    assert {v["package"] for v in full["vulnerabilities"]} == {"requests", "pyyaml"}
    assert [u["package"] for u in full["unverifiable"]] == ["lodash"]  # unpinned: cannot tell
    bare = X.dependency_audit(manifests)
    assert bare["advisories_checked"] is False and "not performed" in bare["method"]["matching"]


def test_secret_scan_finds_and_masks():
    files = {n: art("release_readiness", n) for n in ("config.py", "charge.py", "requirements.txt")}
    r = X.scan_secrets(files)
    assert {f["rule"] for f in r["results"]} == {"password_in_url", "aws_access_key_id", "high_entropy_assignment"}
    dumped = json.dumps(r)
    for secret in ("Sup3rS3cretPwd", "AKIAIOSFODNN7EXAMPLQ", "whsec_9fK2LmQ8vRt4XyZ7pN3aB6cD1eF0gH5j"):
        assert secret not in dumped  # never echoed
    assert X.scan_secrets({"ok.py": "token = os.environ['TOKEN']\npassword = 'changeme'\n"})["findings"] == 0


def test_code_quality_flags_the_planted_function():
    r = X.code_quality({"charge.py": art("release_readiness", "charge.py")})
    top = r["most_complex"][0]
    assert top["function"] == "charge" and top["complexity"] > 10
    for rule in ("bare_except", "use_of_eval", "mutable_default_argument", "high_complexity"):
        assert r["issues_by_rule"].get(rule), rule
    bad = X.code_quality({"a.py": "def f(:\n", "b.py": "def g():\n    '''doc'''\n    return 1\n"})
    assert bad["unparsable_files"][0]["file"] == "a.py" and bad["functions"] == 1


def test_api_diff_breaking_changes_and_bump():
    r = X.api_diff(art("release_readiness", "openapi_base.json"), art("release_readiness", "openapi_head.json"))
    changes = {c["change"] for c in r["breaking_changes"]}
    assert changes == {"operation_removed", "request_field_became_required", "response_field_removed"}
    assert r["required_bump"] == "major" and r["version_bump_declared"] == "minor" and r["version_ok"] is False
    same = X.api_diff(art("release_readiness", "openapi_base.json"), art("release_readiness", "openapi_base.json"))
    assert same["breaking"] == same["additive"] == 0 and same["required_bump"] == "none"


def test_release_gate_never_passes_missing_evidence():
    assert D.release_gate({})["decision"] == "GO-WITH-RISKS"  # nothing evaluated is not GO
    clean = {"tests": {"failed": 0, "errors": 0, "flaky_tests": []},
             "dependencies": {"advisories_checked": True, "by_severity": {}, "unpinned": 0},
             "secrets": {"findings": 0}, "api": {"breaking": 0}, "code_quality": {"complex_functions": 0},
             "change_risk": {"high_risk_commits": 0}}
    assert D.release_gate(clean)["decision"] == "GO"
    assert D.release_gate({**clean, "secrets": {"findings": 1}})["decision"] == "NO-GO"
    no_adv = {**clean, "dependencies": {"advisories_checked": False, "unpinned": 0}}
    r = D.release_gate(no_adv)
    assert r["decision"] == "GO-WITH-RISKS" and "no critical/high vulnerabilities" in r["not_evaluated"]


# =================================================================== ops tools
def test_dora_metrics_and_per_service_failure_rate():
    r = D.dora(art("delivery_performance", "deployments.csv"), art("delivery_performance", "incidents.csv"))
    assert r["deployment_frequency"]["band"] == "elite"
    worst = max(r["per_service"].items(), key=lambda kv: kv[1]["change_failure_rate"])
    assert worst[0] == "checkout-web" and worst[1]["change_failure_rate"] > 0.2
    assert r["time_to_restore_hours"]["source"].startswith("incidents")


def test_cost_anomaly_growth_and_idle_resource():
    r = F.cost_report(art("cloud_cost_capacity", "billing.csv"))
    assert [a["date"] for a in r["daily_anomalies"]] == ["2026-10-12"]
    assert r["daily_anomalies"][0]["largest_service_that_day"] == "data-warehouse"
    assert r["period_change"][0]["service"] == "compute" and r["period_change"][0]["change_pct"] > 30
    assert r["idle_resources"][0]["resource"] == "i-orphan-gpu" and r["unallocated_share"] > 0


def test_capacity_forecasts_only_reliable_trends():
    r = F.capacity_forecast(art("cloud_cost_capacity", "utilization.csv"))
    disk = r["resources"]["db-primary-disk"]
    assert disk["trend"] == "rising" and 5 < disk["forecast"]["days_to_threshold"] < 20
    assert r["resources"]["web-cpu"]["forecast"] is None and r["within_30_days"] == ["db-primary-disk"]


def test_access_review_finds_every_planted_violation():
    r = X.access_review(art("access_review", "iam_users.csv"), as_of="2026-11-25")
    assert [d["user"] for d in r["dormant"]] == ["dave"] and r["never_logged_in"] == ["frank"]
    assert [x["user"] for x in r["privileged_without_mfa"]] == ["carol"]
    assert {x["user"] for x in r["sod_violations"]} == {"bob", "grace"}
    assert [x["user"] for x in r["terminated_but_active"]] == ["erin"]
    assert "heidi" not in json.dumps(r["dormant"])  # disabled accounts are out of scope


# =================================================================== planner + artifacts
@pytest.mark.parametrize("name,expected", [
    ("production_incident", "incident_investigation"), ("release_readiness", "release"),
    ("delivery_performance", "delivery"), ("cloud_cost_capacity", "cost_capacity"),
    ("access_review", "access"), ("design_doc_summary", "summary")])
def test_bundle_objectives_pick_their_workflow(name, expected):
    meta, files = bundle(name)
    assert choose_workflow(meta["objective"], list(files)) == expected
    # vague wording: chosen from the files alone; a lone document is summarised (09aa987; was None, which fell to
    # the generic dataset template)
    assert choose_workflow("please look at this", list(files)) == expected


def test_release_template_only_includes_checks_with_inputs():
    spec = rule_planner.plan_spec("is the release ready to ship?", None, ["junit.xml", "requirements.txt"])
    keys = [t.key for t in spec.tasks]
    assert keys == ["tests", "dependencies", "secrets", "release_gate"]
    gate = spec.tasks[-1]
    assert set(gate.inputs) == {"tests", "dependencies", "secrets"} and all(t.optional for t in spec.tasks[:-1])


def test_artifact_validation():
    with pytest.raises(EAOSError):
        validate_artifacts({"../etc/passwd": "x"})
    with pytest.raises(EAOSError):
        validate_artifacts({"a.txt": "   "})
    with pytest.raises(EAOSError):
        validate_artifacts({f"f{i}.txt": "x" for i in range(11)})


# =================================================================== summarizer
class StubLLM:
    def __init__(self, fail=False):
        self.fail = fail

    async def generate(self, messages, *, schema=None, purpose="", **kw):
        if self.fail:
            raise EAOSError(ErrorCode.PROVIDER_UNAVAILABLE, "model down", retryable=False)
        if schema is not None and schema.__name__ == "ChunkSummary":
            parsed = schema(summary="Idempotency keys stop duplicate charges.", key_points=["keys kept 24 hours"],
                            quotes=["A request that arrives with a known key returns the stored result instead of "
                                    "charging again.", "Keys are kept forever."])
            return LLMResult(parsed.model_dump_json(), parsed, "stub", "stub-7b", 1, 100, 40, 0.0, 3.0)
        if schema is not None:  # research notes
            parsed = schema(context="c", possible_causes=["x"], checks=["y"])
            return LLMResult(parsed.model_dump_json(), parsed, "stub", "stub-7b", 1, 10, 10, 0.0, 1.0)
        return LLMResult("The release is blocked by 2 failing tests.", None, "stub", "stub-7b", 1, 30, 10, 0.0, 1.0)


async def test_summarizer_labels_output_and_checks_quotes():
    agent = TextSummarizerAgent()
    ctx = TaskContext(run_id=uuid.uuid4(), task_key="s", title="s", description="", attempt_no=1, inputs={},
                      tools=ScopedTools(tool_fabric, agent.contract.permitted_tools),
                      artifacts={"document.md": art("design_doc_summary", "document.md")}, llm=StubLLM())
    res = await agent.run(ctx)
    assert res.findings_kind == FindingsKind.MODEL_GENERATED
    assert [q["verified"] for q in res.output["quotes"]] == [True, False]  # invented quote is flagged
    assert res.output["document"]["format"] == "text" and res.output["findings"]["model"] == "stub-7b"


# =================================================================== end-to-end
EXPECTED_RUNS = {
    "production_incident": ("postmortem", lambda o: any("D-1043" in e["event"] for e in o["timeline"])),
    "release_readiness": ("release_gate", lambda o: o["findings"]["decision"] == "NO-GO"),
    "delivery_performance": ("dora", lambda o: o["findings"]["worst_service"] == "checkout-web"),
    "cloud_cost_capacity": ("capacity", lambda o: o["findings"]["within_30_days"] == ["db-primary-disk"]),
    "access_review": ("access_review", lambda o: o["findings"]["counts"]["sod_violations"] == 2),
    "design_doc_summary": ("summary", lambda o: o["findings"]["quotes_verified"] == 1),
}


@pytest.mark.db
@pytest.mark.parametrize("name", sorted(EXPECTED_RUNS))
async def test_every_bundle_runs_end_to_end(sessionmaker, name):
    catalog = AgentCatalog(tool_fabric.available_tools())
    for a in builtin_agents():
        catalog.add(a)
    async with sessionmaker() as s:
        await catalog.sync_to_db(s)
        await s.commit()
    mgr = RunManager(catalog, sessionmaker=lambda: sessionmaker, llm=lambda: StubLLM())
    meta, files = bundle(name)
    spec = rule_planner.plan_spec(meta["objective"], None, list(files))
    run = await mgr.submit(spec, artifacts=files)
    await mgr.wait(run.id, 60)
    from app.db.repositories import RunRepository
    async with sessionmaker() as s:
        row = await RunRepository(s).require_run(run.id)
        tasks = {t.task_key: t for t in row.tasks}
    assert row.state == RunState.SUCCEEDED, {k: (t.state, t.error) for k, t in tasks.items()}
    key, check = EXPECTED_RUNS[name]
    assert check(tasks[key].output), tasks[key].output.get("findings")


# =================================================================== API
@pytest.mark.db
def test_bundle_endpoints_and_run_with_artifacts(db_engine):
    with TestClient(app) as c:
        listing = {b["name"]: b for b in c.get("/api/v1/sample-bundles").json()}
        assert set(listing) == set(EXPECTED_RUNS) and listing["release_readiness"]["synthetic"] is True
        assert c.get("/api/v1/sample-bundles/..%2Fsamples").status_code == 404
        b = c.get("/api/v1/sample-bundles/access_review").json()
        plan = c.post("/api/v1/plans", json={"objective": b["objective"], "planner": "rule",
                                             "artifacts": b["artifacts"]}).json()
        assert [t["key"] for t in plan["plan"]["tasks"]] == ["access_review"] and plan["warnings"] == []
        run_id = c.post("/api/v1/runs", json={"objective": b["objective"], "planner": "rule",
                                              "artifacts": b["artifacts"]}).json()["id"]
        for _ in range(200):
            run = c.get(f"/api/v1/runs/{run_id}").json()
            if not run["active"]:
                break
            time.sleep(0.05)
        assert run["state"] == "SUCCEEDED" and set(run["options"]["artifacts"]) == {"iam_users.csv"}
        bad = c.post("/api/v1/runs", json={"objective": "x", "planner": "rule", "artifacts": {"bad name!": "x"}})
        assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_INPUT"
