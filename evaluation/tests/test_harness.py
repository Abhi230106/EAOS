"""Offline tests for the evaluation harness (no running stack needed): python -m pytest evaluation -q"""
from __future__ import annotations

import filecmp
import importlib.util

import pytest

from evaluation.cases import FAULTS, REWORDINGS, _visible_failure, plan_metrics
from evaluation.client import ROOT
from evaluation.report import render
from evaluation.truth import DOC_FACTS, TRUTH, entity, evaluate, run_timing


def task(cap: str, findings: dict | None = None, details: dict | None = None, state: str = "SUCCEEDED",
         key: str | None = None, deps: list[str] | None = None, **output) -> dict:
    return {"task_key": key or cap, "key": key or cap, "required_capabilities": [cap], "depends_on": deps or [], "state": state,
            "output": {"findings": findings or {}, "details": details or {}, **output} if state == "SUCCEEDED" else None,
            "started_at": "2026-11-25T10:00:00Z", "finished_at": "2026-11-25T10:00:02Z", "error": None}


ACCESS_OK = {"dormant": [{"user": "dave"}], "never_logged_in": ["frank"], "privileged_without_mfa": [{"user": "carol"}],
             "sod_violations": [{"user": "bob"}, {"user": "grace"}], "terminated_but_active": [{"user": "erin"}],
             "privileged_service_accounts": [{"user": "svc-ci"}]}


def test_entity_counts_true_and_false_positives():
    ok, obs, tp, fp, fn = entity({"a", "b"}, {"b", "c"})
    assert (ok, tp, fp, fn) == (False, 1, 1, 1)
    assert "unexpected ['c']" in obs and "missed ['a']" in obs
    assert entity({"a"}, {"a"})[0] is True


def test_access_checks_pass_on_correct_output_and_count_extra_users():
    run = {"tasks": [task("access_review", details=ACCESS_OK)]}
    assert all(r.passed for r in evaluate("access_review", run, {}))
    noisy = {**ACCESS_OK, "dormant": [{"user": "dave"}, {"user": "user07"}]}
    res = {r.id: r for r in evaluate("access_review", {"tasks": [task("access_review", details=noisy)]}, {})}
    assert res["access.dormant"].passed is False and res["access.dormant"].fp == 1


def test_missing_or_failed_evidence_fails_the_check_and_counts_as_a_miss():
    res = evaluate("access_review", {"tasks": []}, {})
    assert all(r.passed is False and "evidence missing" in r.observed and r.fn == 1 for r in res)
    res = evaluate("access_review", {"tasks": [task("access_review", state="FAILED")]}, {})
    assert all("FAILED" in r.observed for r in res)


def test_unexpected_output_shape_is_a_visible_failure_not_a_crash():
    run = {"tasks": [task("dora_metrics", findings={"per_service": "not a dict"})]}
    res = evaluate("delivery_performance", run, {})
    assert res[0].passed is False and "unreadable output" in res[0].observed


def test_incident_window_and_cause_checks():
    tasks = [task("log_pattern_mining", findings={"error_bursts": [
                 {"service": "payments-api", "start": "2026-11-20T10:42:00Z", "end": "2026-11-20T10:50:00Z"}]}),
             task("slo_compliance", findings={"breached": ["payments-api"],
                                              "services": {"payments-api": {"incident_onset": "2026-11-20T10:40:00Z"}}}),
             task("change_correlation", findings={"incidents": [{"service": "payments-api", "top_candidate": "D-1043"}]}),
             task("postmortem_drafting", findings={"candidate_causes": [{"top_candidate": "D-1043"}],
                                                   "breached_services": ["payments-api"]},
                  narrative_status="generated", unverified_numbers=["99"])]
    res = {r.id: r for r in evaluate("production_incident", {"tasks": tasks}, {})}
    assert all(r.passed for r in res.values() if r.kind == "computed")
    assert res["postmortem.unverified_numbers"].value == 1.0 and res["postmortem.unverified_numbers"].passed is None
    tasks[0]["output"]["findings"]["error_bursts"][0]["start"] = "2026-11-20T09:10:00Z"
    res = {r.id: r for r in evaluate("production_incident", {"tasks": tasks}, {})}
    assert res["logs.burst_window"].passed is False


def test_summary_measures_count_facts_and_numbers_not_in_the_source():
    doc = "Keys are kept for 24 hours. Backoff starts at 200 ms."
    t = task("document_summarization", findings={"quotes_total": 2, "quotes_verified": 1},
             summary="Keys live 24 hours and backoff begins at 200 ms; 7 regions are affected.", key_points=[])
    res = {r.id: r for r in evaluate("design_doc_summary", {"tasks": [t]}, {"document.md": doc})}
    assert res["summary.fact_coverage"].value == pytest.approx(2 / len(DOC_FACTS))
    assert res["summary.unsupported_numbers"].value == 1.0 and "'7'" in res["summary.unsupported_numbers"].observed
    assert res["summary.quotes_verified"].value == 0.5


@pytest.mark.parametrize("text", ["at most four attempts", "4 retry attempts"])
def test_fact_patterns_accept_spelled_and_numeric_forms(text):
    import re
    assert re.search(DOC_FACTS["at most 4 attempts"], text)


def test_plan_metrics_exact_duplicates_and_transitive_aggregator_wiring():
    caps = TRUTH["production_incident"].capabilities
    plan = {"tasks": [task("log_pattern_mining", key="logs"), task("slo_compliance", key="slo"),
                      task("change_correlation", key="cc", deps=["logs", "slo"]),
                      task("postmortem_drafting", key="pm", deps=["cc"])]}
    m = plan_metrics(plan, caps)
    assert m["exact"] and m["aggregator_wired"] is True  # logs and slo reach pm through cc
    plan["tasks"][3]["depends_on"] = []
    m = plan_metrics(plan, caps)
    assert m["aggregator_wired"] is False and m["exact"] is False  # right agents, wrong wiring: not exact
    dup = {"tasks": plan["tasks"] + [task("slo_compliance", key="slo2")]}
    m = plan_metrics(dup, caps)
    assert not m["exact"] and m["duplicates"] == 1 and m["recall"] == 1.0
    m = plan_metrics({"tasks": [task("dora_metrics", key="d")]}, caps)
    assert m["recall"] == 0 and m["precision"] == 0 and m["aggregator_wired"] is False


def test_every_bundle_has_rewordings_and_truth():
    bundles = sorted(p.name for p in (ROOT / "samples" / "bundles").iterdir() if (p / "bundle.json").exists())
    assert sorted(REWORDINGS) == bundles == sorted(TRUTH)
    assert all(set(v) == {"rephrased", "terse", "vague"} for v in REWORDINGS.values())
    assert {f.bundle for f in FAULTS} <= set(bundles)


def test_visible_failure_judge_rejects_fabricated_output():
    judge = _visible_failure("access_review")
    failed = {"state": "FAILED", "tasks": [task("access_review", state="FAILED")]}
    assert judge(failed)[0] is True
    fabricated = {"state": "SUCCEEDED", "tasks": [task("access_review")]}
    assert judge(fabricated)[0] is False


def test_run_timing_concurrency():
    run = {"started_at": "2026-11-25T10:00:00Z", "finished_at": "2026-11-25T10:00:02Z",
           "tasks": [task("a"), task("b")]}  # two 2-second tasks in a 2-second run
    assert run_timing(run) == {"wall_s": 2.0, "task_sum_s": 4.0, "concurrency": 2.0, "tasks": 2}
    assert run_timing({"started_at": None, "finished_at": None, "tasks": []}) == {}


def _generator():
    spec = importlib.util.spec_from_file_location("generate_bundles", ROOT / "samples" / "generate_bundles.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_seed_zero_reproduces_the_committed_bundles(tmp_path):
    names = _generator().generate(tmp_path, 0)
    for name in names:
        cmp = filecmp.dircmp(tmp_path / name, ROOT / "samples" / "bundles" / name)
        assert not cmp.diff_files and not cmp.left_only and not cmp.right_only, name


def test_other_seeds_change_noise_but_keep_planted_problems(tmp_path):
    _generator().generate(tmp_path, 3)
    billing = (tmp_path / "cloud_cost_capacity" / "billing.csv").read_text(encoding="utf-8")
    committed = (ROOT / "samples" / "bundles" / "cloud_cost_capacity" / "billing.csv").read_text(encoding="utf-8")
    assert billing != committed
    assert billing.count("i-orphan-gpu,96.0,0") == 60 and "2026-10-12,data-warehouse,data,wh-analytics,2900" in billing


def test_report_renders_computed_percentages():
    check = {"id": "access.dormant", "description": "d", "kind": "computed", "passed": True, "observed": "o",
             "tp": 1, "fp": 0, "fn": 0, "value": None}
    results = {"started_at": "s", "finished_at": "f", "duration_s": 1.0,
               "environment": {"git_commit": "abc", "git_dirty": False,
                               "api_settings": {"llm": {"ollama": {"model": "m"}, "cloud": {"configured": False}}}},
               "config": {"seeds": [0, 1], "planner_repeats": 1, "llm": False},
               "detection": [{"seed": s, "bundle": "access_review", "state": "SUCCEEDED", "submit_s": 0.1,
                              "timing": {"wall_s": 0.2, "task_sum_s": 0.1, "concurrency": 0.5, "tasks": 1},
                              "checks": [check]} for s in (0, 1)],
               "faults": [{"id": "x", "fault": "f", "expected": "e", "passed": False, "observed": "o"}],
               "llm_usage": {"calls": 0, "failed": 0, "tokens_in": 0, "tokens_out": 0}}
    md = render(results)
    assert "100% (2/2) of computed checks passed" in md and "precision 1.000, recall 1.000" in md
    assert "0% (0/1) of fault cases behaved as expected" in md and "`m`" in md


def test_dora_reference_recomputes_from_the_raw_csv():
    csv_text = ("deploy_id,service,deployed_at,first_commit_at,status,caused_incident\n"
                "1,a,x,x,success,false\n2,a,x,x,failed,false\n3,b,x,x,success,true\n4,b,x,x,success,false\n")
    good = task("dora_metrics", findings={"per_service": {"a": {"change_failure_rate": 0.5},
                                                          "b": {"change_failure_rate": 0.5}}})
    res = {r.id: r for r in evaluate("delivery_performance", {"tasks": [good]}, {"deployments.csv": csv_text})}
    assert res["dora.reference"].passed is True
    good["output"]["findings"]["per_service"]["b"]["change_failure_rate"] = 0.0  # missed the caused incident
    res = {r.id: r for r in evaluate("delivery_performance", {"tasks": [good]}, {"deployments.csv": csv_text})}
    assert res["dora.reference"].passed is False


def test_plans_are_compared_by_agent_so_capability_aliases_are_not_penalised():
    cap_agents = {"access_review": {"reviewer"}, "iam_audit": {"reviewer"}, "compliance_check": {"reviewer"},
                  "dora_metrics": {"dora"}}
    alias = {"tasks": [task("iam_audit", key="t")]}
    alias["tasks"][0]["required_capabilities"] = ["access_review", "iam_audit", "compliance_check"]
    m = plan_metrics(alias, {"access_review"}, cap_agents)
    assert m["exact"] and m["agents"] == ["reviewer"]
    unknown = {"tasks": [task("access_review", key="a"), task("made_up", key="b")]}
    m = plan_metrics(unknown, {"access_review"}, cap_agents)
    assert not m["exact"] and m["unroutable_tasks"] == 1 and m["precision"] == 0.5


def test_checks_find_evidence_through_the_assigned_agent():
    t = task("iam_audit", details=ACCESS_OK)
    t["assigned_agent_key"] = "reviewer"
    res = evaluate("access_review", {"tasks": [t]}, {}, {"reviewer": {"access_review", "iam_audit"}})
    assert all(r.passed for r in res)
