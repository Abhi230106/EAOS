"""Machine-checkable ground truth for the sample bundles.

Each check restates one planted fact from ``samples/bundles/*/bundle.json`` as a test on the agents' outputs.
Tolerance bands come from the generator's parameters (``samples/generate_bundles.py``), not from observed
outputs, so the same checks hold for every noise seed. A check sees the run's tasks keyed by capability, so it
does not depend on how the planner named or wired them.

Two kinds of check:
* ``computed``: deterministic agent output; pass/fail. Entity checks also count true/false positives and
  false negatives (for precision and recall).
* ``model``: measurements of model-generated text (fact coverage, unsupported numbers). Reported as numbers,
  never folded into the computed detection score.
"""
from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Callable


@dataclass
class CheckResult:
    id: str
    description: str
    kind: str  # "computed" | "model"
    passed: bool | None  # None for model measurements
    observed: str
    tp: int | None = None
    fp: int | None = None
    fn: int | None = None
    value: float | None = None  # model measurements

    def as_dict(self) -> dict:
        return asdict(self)


class Missing(Exception):
    """The task that should hold the evidence is absent or did not succeed."""


Tasks = dict[str, dict]  # capability -> run task (as returned by GET /api/v1/runs/{id})


def tasks_by_capability(run: dict, agent_caps: dict[str, set[str]] | None = None) -> Tasks:
    """Index tasks by their required capabilities and, when known, every capability of the agent that ran them
    (an LLM plan may ask for ``iam_audit`` where the checks look for ``access_review``: same agent)."""
    out: Tasks = {}
    for t in run["tasks"]:
        caps = list(t["required_capabilities"]) + sorted((agent_caps or {}).get(t.get("assigned_agent_key") or "", ()))
        for c in caps:
            out.setdefault(c, t)
    return out


def out(tasks: Tasks, cap: str) -> tuple[dict, dict]:
    t = tasks.get(cap)
    if t is None:
        raise Missing(f"no task with capability {cap}")
    if t["state"] != "SUCCEEDED" or not t.get("output"):
        raise Missing(f"{t['task_key']} is {t['state']}")
    return t["output"].get("findings") or {}, t["output"].get("details") or {}


def entity(expected: set[str], found: set[str]) -> tuple[bool, str, int, int, int]:
    tp, fp, fn = len(found & expected), len(found - expected), len(expected - found)
    extra = f"; unexpected {sorted(found - expected)}" if fp else ""
    missed = f"; missed {sorted(expected - found)}" if fn else ""
    return found == expected, f"found {sorted(found)}{extra}{missed}", tp, fp, fn


def _t(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _hm(ts: str) -> str:
    return _t(ts).strftime("%H:%M")


# A check function returns (passed, observed) or entity(...)'s 5-tuple.
CheckFn = Callable[[Tasks], tuple]


@dataclass
class Check:
    id: str
    description: str
    fn: CheckFn
    entity: bool = False
    reference: bool = False  # fn(tasks, artifacts): compares with an independent recomputation from the raw data


@dataclass
class ModelMeasure:
    id: str
    description: str
    fn: Callable[[Tasks, dict[str, str]], tuple[float, str]]  # (value, observed); artifacts given for grounding


@dataclass
class BundleTruth:
    bundle: str
    capabilities: set[str]  # what a correct plan contains
    checks: list[Check]
    model: list[ModelMeasure] = field(default_factory=list)


# ------------------------------------------------------------------ production incident
def _burst_services(t: Tasks):
    f, _ = out(t, "log_pattern_mining")
    return entity({"payments-api"}, {b["service"] for b in f.get("error_bursts", [])})


def _burst_window(t: Tasks):
    f, _ = out(t, "log_pattern_mining")
    bursts = [b for b in f.get("error_bursts", []) if b["service"] == "payments-api"]
    ok = [b for b in bursts if "10:38" <= _hm(b["start"]) <= "10:46" and "10:47" <= _hm(b["end"]) <= "10:54"]
    return bool(ok), ", ".join(f"{_hm(b['start'])}-{_hm(b['end'])}" for b in bursts) or "no payments-api burst"


def _slo_breached(t: Tasks):
    f, _ = out(t, "slo_compliance")
    return entity({"payments-api"}, set(f.get("breached", [])))


def _slo_onset(t: Tasks):
    f, _ = out(t, "slo_compliance")
    onset = (f.get("services", {}).get("payments-api") or {}).get("incident_onset")
    return bool(onset) and "10:35" <= _hm(onset) <= "10:45", f"onset {onset}"


def _top_cause(t: Tasks):
    f, _ = out(t, "change_correlation")
    tops = {i.get("service"): i.get("top_candidate") for i in f.get("incidents", [])}
    return tops.get("payments-api") == "D-1043", f"top candidates {tops}"


def _postmortem_cause(t: Tasks):
    f, _ = out(t, "postmortem_drafting")
    causes = {c.get("top_candidate") for c in f.get("candidate_causes", [])}
    return "D-1043" in causes and "payments-api" in f.get("breached_services", []), \
        f"causes {sorted(c for c in causes if c)}, breached {f.get('breached_services')}"


def _postmortem_unverified(t: Tasks, _a: dict) -> tuple[float, str]:
    t_ = t.get("postmortem_drafting")
    if not t_ or t_["state"] != "SUCCEEDED":
        raise Missing("postmortem did not succeed")
    o = t_["output"]
    if o.get("narrative_status") != "generated":
        raise Missing(f"narrative {o.get('narrative_status')}")
    nums = o.get("unverified_numbers") or []
    return float(len(nums)), f"{len(nums)} number(s) in the narrative not found in the computed evidence"


INCIDENT = BundleTruth(
    "production_incident",
    {"log_pattern_mining", "slo_compliance", "change_correlation", "postmortem_drafting"},
    [
        Check("logs.burst_service", "error bursts found only in payments-api", _burst_services, entity=True),
        Check("logs.burst_window", "payments-api burst located at ~10:42-10:50", _burst_window),
        Check("slo.breached", "only payments-api breaches its SLO", _slo_breached, entity=True),
        Check("slo.onset", "payments-api incident onset at ~10:40", _slo_onset),
        Check("changes.top_cause", "deploy D-1043 ranked top candidate cause", _top_cause),
        Check("postmortem.cause", "postmortem names D-1043 and the breached service", _postmortem_cause),
    ],
    [ModelMeasure("postmortem.unverified_numbers", "numbers in the postmortem narrative absent from the evidence",
                  _postmortem_unverified)],
)


# ------------------------------------------------------------------ release readiness
def _failing(t: Tasks):
    f, _ = out(t, "test_analysis")
    return entity({"test_currency_rounding", "test_refund_idempotency"},
                  {n.split("::")[-1] for n in f.get("failing_tests", [])})


def _flaky(t: Tasks):
    f, _ = out(t, "test_analysis")
    return entity({"test_retry_backoff"}, {n.split("::")[-1] for n in f.get("flaky_tests", [])})


def _vulns(t: Tasks):
    f, _ = out(t, "dependency_audit")
    return entity({"requests==2.25.0", "pyyaml==5.3.1"}, set(f.get("vulnerable_packages", [])))


def _severity(t: Tasks):
    _, d = out(t, "dependency_audit")
    sev = {v["package"]: v["severity"] for v in d.get("vulnerabilities", [])}
    return sev == {"requests": "HIGH", "pyyaml": "CRITICAL"}, f"severities {sev}"


def _unverifiable(t: Tasks):
    _, d = out(t, "dependency_audit")
    return entity({"lodash"}, {u["package"] for u in d.get("unverifiable", [])})


def _secrets(t: Tasks):
    _, d = out(t, "secret_detection")
    return entity({"config.py:password_in_url", "config.py:aws_access_key_id", "config.py:high_entropy_assignment"},
                  {f"{r['file']}:{r['rule']}" for r in d.get("results", [])})


def _code_rules(t: Tasks):
    f, _ = out(t, "static_analysis")
    rules = set(f.get("issues_by_rule", {}))
    need = {"use_of_eval", "bare_except", "mutable_default_argument", "high_complexity"}
    worst = (f.get("most_complex") or ["none"])[0]
    m = re.match(r"charge\.py:charge \((\d+)\)", worst)
    return need <= rules and bool(m) and int(m.group(1)) > 10, f"rules {sorted(rules)}; most complex {worst}"


def _api(t: Tasks):
    f, _ = out(t, "api_contract_diff")
    kinds = {c.split(":")[0] for c in f.get("breaking_changes", [])}
    ok, obs, *counts = entity({"operation_removed", "request_field_became_required", "response_field_removed"}, kinds)
    return (ok, obs, *counts)


def _api_version(t: Tasks):
    f, _ = out(t, "api_contract_diff")
    return f.get("version_ok") is False and f.get("required_bump") == "major", \
        f"declared {f.get('version_bump_declared')}, required {f.get('required_bump')}, ok={f.get('version_ok')}"


def _hotspot(t: Tasks):
    _, d = out(t, "change_risk_analysis")
    top = (d.get("hotspots") or [{}])[0].get("path")
    return top == "payments/charge.py", f"top hotspot {top}"


def _wide_untested(t: Tasks):
    _, d = out(t, "change_risk_analysis")
    hits = [c["sha"] for c in d.get("risky_commits", [])
            if any(f.startswith("wide change") for f in c["flags"]) and any("without test" in f for f in c["flags"])]
    return len(hits) == 1, f"{len(hits)} wide commit(s) without test changes"


def _decision(t: Tasks):
    f, _ = out(t, "release_readiness")
    return f.get("decision") == "NO-GO", f"decision {f.get('decision')}"


def _blockers(t: Tasks):
    f, _ = out(t, "release_readiness")
    return entity({"no failing tests", "no critical/high vulnerabilities", "no secrets in code",
                   "API changes versioned correctly"}, set(f.get("blocking_failures", [])))


RELEASE = BundleTruth(
    "release_readiness",
    {"change_risk_analysis", "test_analysis", "dependency_audit", "secret_detection", "static_analysis",
     "api_contract_diff", "release_readiness"},
    [
        Check("tests.failing", "the 2 failing tests", _failing, entity=True),
        Check("tests.flaky", "the flaky test", _flaky, entity=True),
        Check("deps.vulnerable", "the 2 vulnerable pinned packages", _vulns, entity=True),
        Check("deps.severity", "requests HIGH, pyyaml CRITICAL", _severity),
        Check("deps.unverifiable", "unpinned lodash reported as unverifiable", _unverifiable, entity=True),
        Check("secrets.found", "the 3 secrets in config.py, nothing else", _secrets, entity=True),
        Check("code.issues", "eval, bare except, mutable defaults, charge() complexity > 10", _code_rules),
        Check("api.breaking", "the 3 breaking API changes", _api, entity=True),
        Check("api.version", "minor bump declared where a major bump is required", _api_version),
        Check("risk.hotspot", "payments/charge.py is the top hotspot", _hotspot),
        Check("risk.refactor", "exactly one wide commit without test changes", _wide_untested),
        Check("gate.blockers", "gate blocks on tests, vulnerabilities, secrets and API", _blockers, entity=True),
        Check("gate.decision", "decision is NO-GO", _decision),
    ],
)


# ------------------------------------------------------------------ delivery performance
def _worst(t: Tasks):
    f, _ = out(t, "dora_metrics")
    per = {s: v["change_failure_rate"] for s, v in f.get("per_service", {}).items()}
    others = [v for s, v in per.items() if s != "checkout-web"]
    ok = f.get("worst_service") == "checkout-web" and 0.2 <= per.get("checkout-web", 0) <= 0.55 \
        and bool(others) and max(others) <= 0.2
    return ok, f"change failure rates {per}"


def _freq(t: Tasks):
    f, _ = out(t, "dora_metrics")
    per_day = (f.get("deployment_frequency") or {}).get("per_day")
    return per_day is not None and 2.1 <= per_day <= 2.8, f"{per_day} deploys/day (generator mean 2.45)"


def _ttr(t: Tasks):
    f, _ = out(t, "dora_metrics")
    p50 = (f.get("time_to_restore_hours") or {}).get("p50")
    return p50 is not None and 25 / 60 <= p50 <= 4, f"median time to restore {p50} h (planted 25-240 min)"


def _dora_reference(t: Tasks, artifacts: dict[str, str]):
    """Recompute per-service change failure rates straight from deployments.csv (failed, rolled back, or caused an
    incident) and compare. Separates 'the agent is wrong' from 'this sample does not show the planted effect'."""
    f, _ = out(t, "dora_metrics")
    ref: dict[str, list[int]] = {}
    for r in csv.DictReader(io.StringIO(artifacts["deployments.csv"])):
        n = ref.setdefault(r["service"], [0, 0])
        n[0] += 1
        n[1] += r["status"] != "success" or r["caused_incident"] == "true"
    expected = {s: round(b / a, 4) for s, (a, b) in ref.items()}
    got = {s: v["change_failure_rate"] for s, v in f.get("per_service", {}).items()}
    ok = set(got) == set(expected) and all(abs(got[s] - expected[s]) < 1e-3 for s in expected)
    return ok, f"recomputed {expected}; agent {got}"


DELIVERY = BundleTruth(
    "delivery_performance", {"dora_metrics"},
    [
        Check("dora.worst_service", "checkout-web change failure rate ~35-40%, others <= 20%", _worst),
        Check("dora.frequency", "about 2.4 deploys/day", _freq),
        Check("dora.restore", "median restore time within 25-240 min", _ttr),
        Check("dora.reference", "per-service change failure rates equal a recomputation from the CSV",
              _dora_reference, reference=True),
    ],
)


# ------------------------------------------------------------------ cost and capacity
def _anomaly(t: Tasks):
    _, d = out(t, "cloud_cost_analysis")
    days = {a["date"]: a.get("largest_service_that_day") for a in d.get("daily_anomalies", [])}
    ok, obs, *c = entity({"2026-10-12"}, set(days))
    return (ok and days.get("2026-10-12") == "data-warehouse", f"{obs}; driver {days.get('2026-10-12')}", *c)


def _growth(t: Tasks):
    _, d = out(t, "cloud_cost_analysis")
    top = (d.get("period_change") or [{}])[0]
    return top.get("service") == "compute" and 35 <= (top.get("change_pct") or 0) <= 50, \
        f"largest change {top.get('service')} {top.get('change_pct')}% (fleet +45%, diluted by the idle GPU)"


def _idle(t: Tasks):
    _, d = out(t, "cloud_cost_analysis")
    days = (d.get("period") or {}).get("days") or 0
    idle = {r["resource"]: r["cost"] for r in d.get("idle_resources", [])}
    ok, obs, *c = entity({"i-orphan-gpu"}, set(idle))
    per_day = idle.get("i-orphan-gpu", 0) / days if days else 0
    return (ok and abs(per_day - 96) < 0.5, f"{obs}; {per_day:.2f} USD/day", *c)


def _capacity(t: Tasks):
    f, _ = out(t, "capacity_forecasting")
    return entity({"db-primary-disk"}, set(f.get("within_30_days", [])))


def _capacity_days(t: Tasks):
    f, _ = out(t, "capacity_forecasting")
    days = ((f.get("forecasts") or {}).get("db-primary-disk") or {}).get("days_to_threshold")
    return days is not None and 7 <= days <= 15, f"{days} days to 85% (generator: ~11)"


COST = BundleTruth(
    "cloud_cost_capacity", {"cloud_cost_analysis", "capacity_forecasting"},
    [
        Check("cost.anomaly", "spike on 2026-10-12 driven by data-warehouse", _anomaly, entity=True),
        Check("cost.growth", "compute is the largest period-over-period increase", _growth),
        Check("cost.idle", "idle untagged i-orphan-gpu at $96/day", _idle, entity=True),
        Check("capacity.at_risk", "only db-primary-disk reaches 85% within 30 days", _capacity, entity=True),
        Check("capacity.days", "db-primary-disk reaches 85% in roughly 10 days", _capacity_days),
    ],
)


# ------------------------------------------------------------------ access review
def _users(key: str, expected: set[str]) -> CheckFn:
    def fn(t: Tasks):
        _, d = out(t, "access_review")
        return entity(expected, {u if isinstance(u, str) else u["user"] for u in d.get(key, [])})
    return fn


ACCESS = BundleTruth(
    "access_review", {"access_review"},
    [
        Check("access.dormant", "dormant: dave", _users("dormant", {"dave"}), entity=True),
        Check("access.never", "never logged in: frank", _users("never_logged_in", {"frank"}), entity=True),
        Check("access.mfa", "privileged without MFA: carol", _users("privileged_without_mfa", {"carol"}), entity=True),
        Check("access.sod", "SoD conflicts: bob, grace", _users("sod_violations", {"bob", "grace"}), entity=True),
        Check("access.terminated", "terminated but active: erin", _users("terminated_but_active", {"erin"}),
              entity=True),
        Check("access.service", "privileged service account: svc-ci",
              _users("privileged_service_accounts", {"svc-ci"}), entity=True),
    ],
)


# ------------------------------------------------------------------ document summary (model-generated)
DOC_FACTS: dict[str, str] = {
    "keys kept 24 hours": r"24[ -]?(hours?|h\b)",
    "backoff starts at 200 ms": r"200\s?ms",
    "backoff capped at 5 s": r"\b5\s?(s\b|sec|seconds)",
    "at most 4 attempts": r"\b(four|4)\s+(retry\s+)?attempts",
    "41 duplicate charges": r"\b41\b",
    "30-day grace period": r"30[- ]day",
    "3 rollout phases": r"\b(three|3)[- ](rollout\s+)?phases?|phase 3",
}


def _summary_text(t: Tasks) -> str:
    tk = t.get("document_summarization")
    if not tk or tk["state"] != "SUCCEEDED":
        raise Missing("summary did not succeed")
    o = tk["output"]
    return " ".join([o.get("summary") or ""] + list(o.get("key_points") or []))


def _fact_coverage(t: Tasks, _a: dict) -> tuple[float, str]:
    text = _summary_text(t)
    hit = [k for k, rx in DOC_FACTS.items() if re.search(rx, text, re.I)]
    return len(hit) / len(DOC_FACTS), f"{len(hit)}/{len(DOC_FACTS)} key facts: {', '.join(hit) or 'none'}"


def _unsupported_numbers(t: Tasks, artifacts: dict) -> tuple[float, str]:
    text = _summary_text(t)
    source = " ".join(artifacts.values())
    nums = set(re.findall(r"\d+(?:\.\d+)?", text))
    bad = sorted(n for n in nums if not re.search(rf"(?<![\d.]){re.escape(n)}(?![\d])", source))
    return float(len(bad)), f"{len(bad)} of {len(nums)} number(s) not in the document" + (f": {bad}" if bad else "")


def _quotes(t: Tasks, _a: dict) -> tuple[float, str]:
    f, _ = out(t, "document_summarization")
    total, ok = f.get("quotes_total") or 0, f.get("quotes_verified") or 0
    if not total:
        return 0.0, "no quotes"
    return ok / total, f"{ok}/{total} quotes found verbatim"


SUMMARY = BundleTruth(
    "design_doc_summary", {"document_summarization"}, [],
    [
        ModelMeasure("summary.fact_coverage", "share of the 7 key facts stated in the summary", _fact_coverage),
        ModelMeasure("summary.unsupported_numbers", "numbers in the summary absent from the document",
                     _unsupported_numbers),
        ModelMeasure("summary.quotes_verified", "share of quoted sentences found verbatim", _quotes),
    ],
)

TRUTH: dict[str, BundleTruth] = {b.bundle: b for b in (INCIDENT, RELEASE, DELIVERY, COST, ACCESS, SUMMARY)}


def evaluate(bundle: str, run: dict, artifacts: dict[str, str],
             agent_caps: dict[str, set[str]] | None = None) -> list[CheckResult]:
    truth, tasks = TRUTH[bundle], tasks_by_capability(run, agent_caps)
    results: list[CheckResult] = []
    for c in truth.checks:
        try:
            r = c.fn(tasks, artifacts) if c.reference else c.fn(tasks)
        except Missing as exc:
            results.append(CheckResult(c.id, c.description, "computed", False, f"evidence missing: {exc}",
                                       *((0, 0, 1) if c.entity else ())))
            continue
        except (KeyError, TypeError, ValueError, IndexError, AttributeError) as exc:  # output shape changed: shown as a failure
            results.append(CheckResult(c.id, c.description, "computed", False, f"unreadable output: {exc!r}"))
            continue
        passed, observed, *counts = r
        results.append(CheckResult(c.id, c.description, "computed", bool(passed), observed,
                                   *(counts if c.entity else ())))
    for m in truth.model:
        try:
            value, observed = m.fn(tasks, artifacts)
            results.append(CheckResult(m.id, m.description, "model", None, observed, value=value))
        except Missing as exc:
            results.append(CheckResult(m.id, m.description, "model", None, f"not measured: {exc}"))
    return results


def run_timing(run: dict) -> dict[str, Any]:
    """Measured from the run's own timestamps: wall time, summed task time, and their ratio (concurrency)."""
    if not run.get("started_at") or not run.get("finished_at"):
        return {}
    wall = (_t(run["finished_at"]) - _t(run["started_at"])).total_seconds()
    spans = [(_t(t["started_at"]), _t(t["finished_at"])) for t in run["tasks"] if t["started_at"] and t["finished_at"]]
    busy = sum((b - a).total_seconds() for a, b in spans)
    return {"wall_s": round(wall, 4), "task_sum_s": round(busy, 4),
            "concurrency": round(busy / wall, 3) if wall > 0 else None, "tasks": len(run["tasks"])}


def dumps(obj: Any) -> str:
    return json.dumps(obj, indent=1, default=str)
