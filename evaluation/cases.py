"""Planner test cases and fault-injection cases.

Planner cases: for each bundle, the bundle's own objective plus three hand-written rewordings: a different
phrasing, a terse one, and a vague one that names no task ("have a look at these files"). They are written
test inputs, not collected user requests. The expected plan is the bundle's capability set (truth.py); for
workflows with an aggregator (release gate, postmortem), the aggregator must depend on every other task.

Fault cases: a bundle with one artifact removed or corrupted, and the behaviour a correct system must show
(fail visibly, never fabricate, let the aggregator report the gap).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

# bundle -> rewordings (the bundle's own objective is added by the runner as variant "original")
REWORDINGS: dict[str, dict[str, str]] = {
    "production_incident": {
        "rephrased": "Payments went down on Nov 20. Work out what happened from the logs and request metrics, "
                     "tell me which deploy is to blame, and write up the incident.",
        "terse": "payments outage root cause + postmortem",
        "vague": "Have a look at these files and tell me what matters.",
    },
    "release_readiness": {
        "rephrased": "Can we ship payments 1.5.0? Check the test results, dependencies, secrets, code quality, "
                     "API compatibility and recent change risk, then give a go/no-go.",
        "terse": "release 1.5.0 go/no-go",
        "vague": "Have a look at these files and tell me what matters.",
    },
    "delivery_performance": {
        "rephrased": "How is our software delivery performing? Compute deployment frequency, lead time, change "
                     "failure rate and time to restore.",
        "terse": "DORA metrics please",
        "vague": "Have a look at these files and tell me what matters.",
    },
    "cloud_cost_capacity": {
        "rephrased": "Our cloud bill went up. Find what is driving spend and which resources will hit their "
                     "capacity limits soon.",
        "terse": "cloud spend and capacity forecast",
        "vague": "Have a look at these files and tell me what matters.",
    },
    "access_review": {
        "rephrased": "For our SOC 2 audit, review who has access to what: dormant accounts, missing MFA, "
                     "segregation-of-duties conflicts and leavers who still have access.",
        "terse": "IAM access review",
        "vague": "Have a look at these files and tell me what matters.",
    },
    "design_doc_summary": {
        "rephrased": "Give me a short summary of this design document with its key decisions.",
        "terse": "tl;dr of the doc",
        "vague": "Have a look at these files and tell me what matters.",
    },
}

AGGREGATORS = {"release_readiness", "postmortem_drafting"}


CapAgents = dict[str, set[str]]  # capability -> agents declaring it (GET /api/v1/capabilities)


def task_agents(caps: list[str], cap_agents: CapAgents | None) -> frozenset[str]:
    """The agents able to run a task: those declaring every required capability. Without a registry map, the
    capability names stand in for agents (one capability per agent)."""
    if cap_agents is None:
        return frozenset(caps[:1])
    sets = [cap_agents.get(c, set()) for c in caps]
    return frozenset(set.intersection(*sets)) if sets else frozenset()


def plan_metrics(plan: dict, expected: set[str], cap_agents: CapAgents | None = None) -> dict:
    """Compare the agents a plan routes to with those of the expected capabilities; check aggregator wiring.

    Agents declare several capability names (e.g. the access reviewer also declares ``iam_audit``), so plans are
    compared by agent, not by capability name. A task no agent can run counts against precision."""
    want = {a for c in expected for a in task_agents([c], cap_agents)}
    per_task = [task_agents(t["required_capabilities"], cap_agents) for t in plan["tasks"]]
    unroutable = sum(1 for s in per_task if not s)
    got_list = [a for s in per_task for a in s]
    got = set(got_list)
    tp = len(got & want)
    denominator = len(got) + unroutable
    precision = tp / denominator if denominator else 0.0
    recall = tp / len(want) if want else 1.0
    union = got | want
    wiring = None
    agg_agents = {a for c in expected & AGGREGATORS for a in task_agents([c], cap_agents)}
    if agg_agents:
        agg = [t for t, s in zip(plan["tasks"], per_task) if s & agg_agents]
        if agg:
            deps = _ancestors(plan, agg[0]["key"])
            wiring = {t["key"] for t in plan["tasks"] if t is not agg[0]} <= deps
        else:
            wiring = False
    return {"capabilities": sorted({c for t in plan["tasks"] for c in t["required_capabilities"]}),
            "agents": sorted(got),
            "exact": got == want and len(got_list) == len(got) and not unroutable and wiring is not False,
            "precision": round(precision, 4), "recall": round(recall, 4),
            "jaccard": round(tp / (len(union) + unroutable), 4) if union or unroutable else 1.0,
            "duplicates": len(got_list) - len(got), "unroutable_tasks": unroutable,
            "aggregator_wired": wiring, "tasks": len(plan["tasks"])}


def _ancestors(plan: dict, key: str) -> set[str]:
    by_key = {t["key"]: t for t in plan["tasks"]}
    seen: set[str] = set()
    stack = list(by_key[key]["depends_on"])
    while stack:
        k = stack.pop()
        if k in seen or k not in by_key:
            continue
        seen.add(k)
        stack.extend(by_key[k]["depends_on"])
    return seen


# ------------------------------------------------------------------ fault injection
@dataclass
class FaultCase:
    id: str
    bundle: str
    description: str
    expectation: str
    mutate: Callable[[dict[str, str]], dict[str, str]]
    judge: Callable[[dict], tuple[bool, str]]  # run -> (behaved correctly, observed)
    objective: str | None = None  # default: the bundle's objective
    refusal_ok: bool = False  # rejecting the request with a validation error (4xx) also counts as correct


def _task(run: dict, cap: str) -> dict | None:
    return next((t for t in run["tasks"] if cap in t["required_capabilities"]), None)


def _drop(*names: str):
    return lambda a: {k: v for k, v in a.items() if k not in names}


def _replace(name: str, content: str):
    return lambda a: {**a, name: content}


def _gate_reports_gap(run: dict, word: str) -> tuple[bool, str]:
    gate = _task(run, "release_readiness")
    if not gate or gate["state"] != "SUCCEEDED":
        return False, f"gate {gate['state'] if gate else 'absent'}"
    f = gate["output"]["findings"]
    gap = str(f.get("not_evaluated")) + str(f.get("unavailable_evidence"))
    tests = _task(run, "test_analysis")
    ok = f.get("decision") == "NO-GO" and word in gap.lower()
    return ok, (f"decision {f.get('decision')}; tests task {tests['state'] if tests else 'not planned'}; "
                f"not evaluated {f.get('not_evaluated')}; unavailable {f.get('unavailable_evidence')}")


def _corrupt_junit(run: dict) -> tuple[bool, str]:
    tests = _task(run, "test_analysis")
    ok, obs = _gate_reports_gap(run, "test")
    # the corrupt file must not produce a "passing" test result
    return ok and tests is not None and tests["state"] == "FAILED", obs


def _slo_gap(run: dict) -> tuple[bool, str]:
    slo, pm = _task(run, "slo_compliance"), _task(run, "postmortem_drafting")
    if not pm:
        return False, "no postmortem task"
    causes = (pm.get("output") or {}).get("findings", {}).get("candidate_causes")
    ok = slo is not None and slo["state"] == "FAILED" and pm["state"] == "SUCCEEDED"
    return ok, (f"slo {slo['state'] if slo else 'absent'}; postmortem {pm['state']}; causes {causes}; "
                f"run {run['state']}")


def _visible_failure(cap: str):
    def judge(run: dict) -> tuple[bool, str]:
        t = _task(run, cap)
        if not t:
            return False, "task not planned"
        err = (t.get("error") or {}).get("message", "")
        return t["state"] == "FAILED" and run["state"] == "FAILED" and not t.get("output"), \
            f"task {t['state']}, run {run['state']}: {err[:140]}"
    return judge


FAULTS: list[FaultCase] = [
    FaultCase("release.no_test_evidence", "release_readiness",
              "junit.xml and test_history.csv removed",
              "tests are not planned; the gate still decides NO-GO and lists tests as not evaluated",
              _drop("junit.xml", "test_history.csv"), lambda r: _gate_reports_gap(r, "test")),
    FaultCase("release.corrupt_junit", "release_readiness",
              "junit.xml truncated mid-element",
              "the test task fails (never 'passes'); the gate decides NO-GO and reports the missing evidence",
              _replace("junit.xml", '<?xml version="1.0"?>\n<testsuite name="payments" tests="10"><testcase'),
              _corrupt_junit),
    FaultCase("incident.corrupt_requests", "production_incident",
              "requests.csv replaced by a file without the expected columns",
              "the SLO task fails visibly; the postmortem is still drafted from the remaining evidence",
              _replace("requests.csv", "when,what\nyesterday,something\n"), _slo_gap),
    FaultCase("access.empty_export", "access_review",
              "iam_users.csv is empty",
              "rejected at submission as invalid input, or the access review fails with no output",
              _replace("iam_users.csv", ""), _visible_failure("access_review"), refusal_ok=True),
    FaultCase("delivery.wrong_columns", "delivery_performance",
              "deployments.csv has unrelated columns",
              "the DORA task fails with an error and no output; the run fails",
              _replace("deployments.csv", "name,colour\nwidget,blue\n"), _visible_failure("dora_metrics")),
]
