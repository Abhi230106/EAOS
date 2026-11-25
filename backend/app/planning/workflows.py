"""Deterministic workflow templates for the rule planner (docs/agents.md, "Workflows").

A template is chosen from the objective's wording and the artifacts supplied; each template only includes
the agents whose inputs are present, and wires their outputs through declared inputs. Analysis steps that
feed an aggregator (gatekeeper, postmortem) are optional, so one bad input does not block the decision;
the aggregator reports what it could not evaluate.
"""
from __future__ import annotations

import fnmatch
import re
from typing import Any

from app.contracts.plan import PlanSpec, TaskSpec

_WORKFLOW_WORDS: list[tuple[str, list[str]]] = [
    ("release", [r"\brelease\b", r"\bship\b", r"go[ /-]?(or )?no[ -]?go", r"quality gate", r"ready to (deploy|ship)"]),
    ("incident_investigation", [r"outage", r"postmortem", r"post-mortem", r"\blogs?\b", r"\bslo\b", r"error budget",
                                r"root cause", r"which (change|deploy)"]),
    ("delivery", [r"\bdora\b", r"delivery performance", r"deployment frequency", r"lead time"]),
    ("cost_capacity", [r"\bcosts?\b", r"\bspend", r"finops", r"budget", r"capacity", r"run out"]),
    ("access", [r"access review", r"\biam\b", r"permission", r"soc ?2", r"privileged", r"entitlement"]),
    ("summary", [r"summari[sz]e", r"summary of", r"tl;?dr"]),
]
_WORKFLOW_FILES: dict[str, list[str]] = {
    "release": ["junit*.xml", "openapi_*.json", "git_log*", "test_history*.csv", "advisories*.json"],
    "incident_investigation": ["*.log", "requests*.csv", "deploys*.csv"],
    "delivery": ["deployments*.csv"],
    "cost_capacity": ["billing*.csv", "utilization*.csv"],
    "access": ["iam*.csv", "*users*.csv"],
    "summary": ["*.md", "*.txt", "*.pdf"],
}


def _has(names: list[str], *patterns: str) -> list[str]:
    return [n for n in names if any(fnmatch.fnmatch(n.lower(), p) for p in patterns)]


def choose_workflow(objective: str, artifact_names: list[str]) -> str | None:
    text = objective.lower()
    for wf, words in _WORKFLOW_WORDS:
        if any(re.search(w, text) for w in words):
            if wf == "summary" and not _has(artifact_names, *_WORKFLOW_FILES["summary"]):
                continue
            return wf
    scores = {wf: len(_has(artifact_names, *pats)) for wf, pats in _WORKFLOW_FILES.items() if wf != "summary"}
    best = max(scores.items(), key=lambda kv: kv[1]) if scores else (None, 0)
    if best[1]:
        return best[0]
    # Nothing but documents (e.g. "have a look at this" + design.md): summarising is the only workflow that fits.
    # Checked last, because .txt files also appear in other workflows (git_log.txt).
    return "summary" if _has(artifact_names, *_WORKFLOW_FILES["summary"]) else None


def _task(key: str, title: str, caps: list[str], *, deps: list[str] | None = None, inputs: dict[str, Any] | None = None,
          optional: bool = False, description: str = "") -> TaskSpec:
    return TaskSpec(key=key, title=title, description=description, required_capabilities=caps,
                    depends_on=deps or [], inputs=inputs or {}, optional=optional)


def build(workflow: str, objective: str, names: list[str]) -> PlanSpec | None:
    tasks: list[TaskSpec] = []
    one = lambda *p: (_has(names, *p) or [None])[0]  # noqa: E731

    if workflow == "release":
        feeds: dict[str, str] = {}
        if (g := one("git_log*")):
            tasks.append(_task("change_risk", "Change risk and hotspots", ["change_risk_analysis"],
                               inputs={"source": g}, optional=True))
            feeds["change_risk"] = "change_risk"
        junit, hist = one("junit*.xml"), one("test_history*.csv")
        if junit or hist:
            inp = {"source": junit or hist}
            if junit and hist:
                inp["history_source"] = hist
            tasks.append(_task("tests", "Test results and flaky tests", ["test_analysis"], inputs=inp, optional=True))
            feeds["tests"] = "tests"
        manifests = _has(names, "requirements*.txt", "package.json")
        if manifests:
            inp = {"sources": manifests}
            if (adv := one("advisories*.json")):
                inp["advisories"] = adv
            tasks.append(_task("dependencies", "Dependency and vulnerability audit", ["dependency_audit"],
                               inputs=inp, optional=True))
            feeds["dependencies"] = "dependencies"
        if names:
            tasks.append(_task("secrets", "Secret scan of all files", ["secret_detection"], optional=True))
            feeds["secrets"] = "secrets"
        if _has(names, "*.py"):
            tasks.append(_task("code_quality", "Code quality (Python)", ["static_analysis"], optional=True))
            feeds["code_quality"] = "code_quality"
        base, head = one("openapi_base*.json", "*base*.json"), one("openapi_head*.json", "*head*.json")
        if base and head:
            tasks.append(_task("api_contract", "API contract diff", ["api_contract_diff"],
                               inputs={"base": base, "head": head}, optional=True))
            feeds["api"] = "api_contract"
        if not tasks:
            return None
        tasks.append(_task("release_gate", "Release go / no-go decision", ["release_readiness"],
                           deps=[t.key for t in tasks],
                           inputs={role: {"ref": f"{key}.findings"} for role, key in feeds.items()}))
        rationale = "release-readiness template: one check per supplied artifact type, then the release gate"

    elif workflow == "incident_investigation":
        upstream: dict[str, str] = {}
        if (log := one("*.log")):
            tasks.append(_task("logs", "Log patterns and error bursts", ["log_pattern_mining"], inputs={"source": log},
                               optional=True))
            upstream["log_findings"] = "logs"
        if (req := one("requests*.csv")):
            tasks.append(_task("slo", "SLO compliance and error budget", ["slo_compliance"], inputs={"source": req},
                               optional=True))
            upstream["slo_findings"] = "slo"
        if not upstream:
            return None
        if (dep := one("deploys*.csv", "changes*.csv")):
            tasks.append(_task("change_correlation", "Correlate changes with the incident", ["change_correlation"],
                               deps=list(upstream.values()), optional=True,
                               inputs={"source": dep, **{k: {"ref": f"{v}.findings"} for k, v in upstream.items()}}))
            upstream["correlation_findings"] = "change_correlation"
        tasks.append(_task("postmortem", "Draft postmortem", ["postmortem_drafting"], deps=list(upstream.values()),
                           inputs={k: {"ref": f"{v}.findings"} for k, v in upstream.items()}))
        rationale = "incident-investigation template: logs and SLOs locate the incident, changes are correlated, " \
                    "then a postmortem is drafted"

    elif workflow == "delivery":
        if not (dep := one("deployments*.csv")):
            return None
        inp: dict[str, Any] = {"source": dep}
        if (inc := one("incidents*.csv")):
            inp["incidents"] = inc
        tasks.append(_task("dora", "DORA delivery metrics", ["dora_metrics"], inputs=inp))
        rationale = "delivery template: DORA metrics from deployment (and incident) history"

    elif workflow == "cost_capacity":
        if (bill := one("billing*.csv", "*cost*.csv")):
            tasks.append(_task("cost", "Cloud cost analysis", ["cloud_cost_analysis"], inputs={"source": bill}))
        if (util := one("utilization*.csv", "*capacity*.csv")):
            tasks.append(_task("capacity", "Capacity forecast", ["capacity_forecasting"], inputs={"source": util}))
        if not tasks:
            return None
        rationale = "cost-and-capacity template: cost analysis and capacity forecast run in parallel"

    elif workflow == "access":
        if not (iam := one("iam*.csv", "*users*.csv")):
            return None
        tasks.append(_task("access_review", "Access review", ["access_review"], inputs={"source": iam}))
        rationale = "access-review template"

    elif workflow == "summary":
        if not (doc := one("*.md", "*.txt", "*.pdf")):
            return None
        tasks.append(_task("summary", "Summarise the document", ["document_summarization"], inputs={"source": doc}))
        rationale = "document-summary template (model-generated output)"
    else:
        return None
    return PlanSpec(objective=objective, tasks=tasks, planner="rule", rationale=rationale)
