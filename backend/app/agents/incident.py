"""v1 incident-analysis agents (Stage 8).

Each class subclasses its legacy agent, so the agent id, registry row and the
legacy ``execute`` used by ``/orchestrate`` stay as they were, and adds the v1
``run(ctx)``. What changes for both paths: capabilities and descriptions now
say only what the agent really does (the anomaly detector no longer claims
``statistical_analysis``; the reporter no longer claims ``summarization``).

Provenance: computed agents return ``findings_kind=computed`` and every number
comes from ``stats_tool``. The research agent is model-generated and says so.
The report keeps a computed ``facts`` section and an optional model-generated
``narrative`` apart, and lists any number in the narrative it cannot find in
the facts.

Every agent output has ``summary`` (one line) and ``findings`` (compact,
computed) so downstream tasks reference ``<task>.findings``.
"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from pydantic import BaseModel, Field

from app.agents.base import HealthReport
from app.agents.initial_agents import (
    AnomalyDetectionAgent, DataQualityAgent, ReportAgent, ResearchAgent, RiskAnalysisAgent,
    StatisticalAnalysisAgent, VerificationAgent,
)
from app.contracts.agent import AgentResult, ExecutionMetrics
from app.contracts.enums import AgentStatus, FindingsKind, RuntimeType
from app.core.errors import EAOSError, ErrorCode

OBJ, ARR, STR, NUM, INT = {"type": "object"}, {"type": "array"}, {"type": "string"}, {"type": "number"}, {"type": "integer"}
NULLABLE_STR = {"type": ["string", "null"]}


def _schema(required: list[str], **props: Any) -> dict[str, Any]:
    return {"type": "object", "required": required, "properties": props}


async def _stats(ctx, method: str, **kwargs: Any) -> Any:
    """Call stats_tool off the event loop; bad data is a non-retryable INVALID_INPUT."""
    try:
        return await asyncio.to_thread(ctx.tools.call, "stats_tool", method, **kwargs)
    except ValueError as exc:
        raise EAOSError(ErrorCode.INVALID_INPUT, str(exc), retryable=False) from exc


def _dataset(ctx) -> str:
    if not ctx.dataset_csv or not ctx.dataset_csv.strip():
        raise EAOSError(ErrorCode.INVALID_INPUT, "this run has no dataset", retryable=False)
    return ctx.dataset_csv


def _metrics(result: Any) -> ExecutionMetrics:
    return ExecutionMetrics(tokens_in=result.tokens_in, tokens_out=result.tokens_out, cost_usd=result.cost_usd)


# =========================================================================== computed
class DataQualityV1(DataQualityAgent):
    def __init__(self):
        super().__init__()
        self.description = ("Computes data quality facts: missing values per column, completeness, exact duplicate "
                            "rows, constant columns and mostly-numeric columns with non-numeric entries.")
        self.capabilities = ["data_validation", "quality_assessment", "missing_value_detection"]
        self.permitted_tools = ("file_tool", "stats_tool")  # file_tool: legacy execute; stats_tool: run
        self.input_schema = _schema([])
        self.output_schema = _schema(["findings", "summary"], findings=OBJ, summary=STR, method=STR)

    async def run(self, ctx) -> AgentResult:
        q = await _stats(ctx, "quality", csv_text=_dataset(ctx))
        method = q.pop("method")
        summary = (f"Completeness {q['completeness']:.1%}; {q['missing_cells']} missing cell(s), "
                   f"{q['duplicate_rows']} duplicate row(s), {len(q['constant_columns'])} constant column(s).")
        return AgentResult.ok({"findings": q, "summary": summary, "method": method})


class AnomalyDetectionV1(AnomalyDetectionAgent):
    def __init__(self):
        super().__init__()
        self.description = ("Flags numeric outliers per column with z-score (|z| >= 3, sample std) and Tukey IQR "
                            "fences (k = 1.5); reports which method flagged each value.")
        self.capabilities = ["anomaly_detection", "outlier_detection"]
        self.permitted_tools = ("python_calc", "stats_tool")
        self.input_schema = _schema([], columns={"type": "array", "items": STR})
        self.output_schema = _schema(["anomalies", "count", "findings", "summary"], anomalies=ARR, count=INT,
                                     rows_affected=INT, columns=OBJ, method=OBJ, findings=OBJ, summary=STR)

    async def run(self, ctx) -> AgentResult:
        out = await _stats(ctx, "outliers", csv_text=_dataset(ctx), columns=ctx.inputs.get("columns"))
        by_column: dict[str, int] = {}
        for a in out["anomalies"]:
            by_column[a["column"]] = by_column.get(a["column"], 0) + 1
        findings = {"count": out["count"], "rows_affected": out["rows_affected"], "by_column": by_column,
                    "method": out["method"]}
        ctx.emit("outlier scan finished", anomalies=out["count"], columns=len(out["columns"]))
        summary = (f"{out['count']} outlier value(s) in {out['rows_affected']} row(s) across "
                   f"{len(by_column)} column(s)." if out["count"] else "No outliers found by z-score or IQR.")
        return AgentResult.ok({**out, "findings": findings, "summary": summary})


class StatisticalAnalysisV1(StatisticalAnalysisAgent):
    def __init__(self):
        super().__init__()
        self.description = ("Computes per-component statistics (mean, median, max per numeric column, grouped by "
                            "a detected or given category column) and Pearson correlations between numeric columns.")
        self.capabilities = ["statistical_analysis", "correlation_analysis", "descriptive_statistics"]
        self.permitted_tools = ("python_calc", "stats_tool")
        self.input_schema = _schema([], group_by=STR)
        self.output_schema = _schema(["group_by", "findings", "summary"], group_by=NULLABLE_STR, groups=OBJ,
                                     correlations=ARR, strong_correlations=ARR, numeric_columns=ARR, method=STR,
                                     findings=OBJ, summary=STR)

    async def run(self, ctx) -> AgentResult:
        out = await _stats(ctx, "group_stats", csv_text=_dataset(ctx), group_by=ctx.inputs.get("group_by"))
        findings = {"group_by": out["group_by"], "groups": len(out["groups"]),
                    "strong_correlations": out["strong_correlations"], "method": out["method"]}
        parts = [f"{len(out['groups'])} group(s) by '{out['group_by']}'" if out["group_by"] else "no category column"]
        parts.append(f"{len(out['strong_correlations'])} strong correlation(s)")
        return AgentResult.ok({**out, "findings": findings, "summary": "; ".join(parts) + "."})


class VerificationV1(VerificationAgent):
    def __init__(self):
        super().__init__()
        self.description = ("Independently re-checks flagged outliers with a robust modified z-score "
                            "(median/MAD, threshold 3.5) that shares no statistic with the detector; reports "
                            "which candidates are confirmed and the agreement rate.")
        self.capabilities = ["verification", "consistency_checking", "validation"]
        self.permitted_tools = ("stats_tool",)
        self.input_schema = _schema(["anomalies"], anomalies=ARR)
        self.output_schema = _schema(["confirmed", "checked", "findings", "summary"], confirmed=ARR, results=ARR,
                                     checked=INT, agreement_rate={"type": ["number", "null"]}, method=STR,
                                     findings=OBJ, summary=STR)

    async def run(self, ctx) -> AgentResult:
        candidates = ctx.inputs["anomalies"]
        out = await _stats(ctx, "robust_check", csv_text=_dataset(ctx), candidates=candidates)
        confirmed = [r for r in out["results"] if r["status"] == "confirmed"]
        findings = {"candidates": len(candidates), "checked": out["checked"], "confirmed": out["confirmed"],
                    "agreement_rate": out["agreement_rate"], "method": out["method"]}
        if out["checked"]:
            summary = f"{out['confirmed']} of {out['checked']} candidate(s) confirmed by the robust check."
        else:
            summary = "Nothing to verify." if not candidates else "No candidate could be checked."
        return AgentResult.ok({"confirmed": confirmed, "results": out["results"], "checked": out["checked"],
                               "agreement_rate": out["agreement_rate"], "method": out["method"],
                               "findings": findings, "summary": summary})


class RiskAnalysisV1(RiskAnalysisAgent):
    def __init__(self):
        super().__init__()
        self.description = ("Classifies confirmed anomalies into severity bands by robust z (critical >= 10, "
                            "high >= 6, medium >= 3.5), ranks affected components and derives actions only "
                            "from those computed facts.")
        self.capabilities = ["risk_analysis", "severity_assessment"]
        self.permitted_tools = ("stats_tool",)
        self.input_schema = _schema(["confirmed"], confirmed=ARR, group_by=NULLABLE_STR)
        self.output_schema = _schema(["overall", "counts", "findings", "summary"], overall=STR, counts=OBJ,
                                     items=ARR, components=ARR, rows_affected=INT, share_of_rows={},
                                     policy=OBJ, actions=ARR, findings=OBJ, summary=STR)

    async def run(self, ctx) -> AgentResult:
        csv_text = _dataset(ctx)
        group_by = ctx.inputs.get("group_by") or await _stats(ctx, "choose_group_column", csv_text=csv_text)
        rows = (await _stats(ctx, "quality", csv_text=csv_text))["rows"]
        out = await _stats(ctx, "risk_matrix", confirmed=ctx.inputs["confirmed"], rows=rows, group_by=group_by)
        actions = [
            f"Investigate {c['component']}: {c['anomalies']} confirmed anomaly(ies), worst {c['worst_severity']}, "
            f"in {', '.join(c['columns'])}."
            for c in out["components"] if c["worst_severity"] in ("critical", "high")
        ]
        findings = {"overall": out["overall"], "counts": out["counts"], "top_components": out["components"][:5],
                    "rows_affected": out["rows_affected"], "share_of_rows": out["share_of_rows"],
                    "policy": out["policy"]}
        summary = (f"Overall risk {out['overall']}: " + ", ".join(f"{v} {k}" for k, v in out["counts"].items() if v)
                   + "." if out["items"] else "No confirmed anomalies; overall risk none.")
        return AgentResult.ok({**out, "actions": actions, "findings": findings, "summary": summary})


# =========================================================================== model-generated
class ResearchNotes(BaseModel):
    context: str = Field(description="what these symptoms usually indicate in operations, in 2-4 sentences")
    possible_causes: list[str] = Field(min_length=1, max_length=6)
    checks: list[str] = Field(min_length=1, max_length=6, description="concrete things an engineer should check")


class _LLMHealth:
    async def health_check(self, available_tools) -> HealthReport:
        from app.llm.gateway import get_llm_gateway
        try:
            gw = get_llm_gateway()
            status = (await gw.health())["providers"].get(gw.default_provider, {})
        except Exception as exc:  # noqa: BLE001
            return HealthReport(AgentStatus.OFFLINE, {"llm": f"{type(exc).__name__}: {exc}"})
        if not status.get("ok"):
            return HealthReport(AgentStatus.OFFLINE, {"llm": status})
        return HealthReport(AgentStatus.ONLINE, {"llm_provider": gw.default_provider,
                                                 "model": status.get("default_model")})


class ResearchV1(_LLMHealth, ResearchAgent):
    def __init__(self):
        super().__init__()
        self.description = ("LLM-generated operational context for the computed findings: likely causes and "
                            "checks to run. Model-generated, not verified against the data.")
        self.capabilities = ["research", "evidence_analysis", "information_synthesis"]
        self.runtime_type = RuntimeType.LLM
        self.permitted_tools = ()
        self.timeout_s = 180.0
        self.input_schema = _schema([], profile_summary=STR, anomaly_summary=STR)
        self.output_schema = _schema(["findings", "summary"], findings=OBJ, summary=STR, disclaimer=STR)

    async def run(self, ctx) -> AgentResult:
        facts = {k: v for k, v in ctx.inputs.items() if v}
        if not facts:
            return AgentResult.fail(ErrorCode.INVALID_INPUT, "research needs at least one computed summary",
                                    retryable=False)
        messages = [
            {"role": "system", "content": "You are an SRE assistant. Using only the computed findings given, "
                                          "explain what they commonly indicate and what to check. Do not invent "
                                          "numbers, names or measurements that are not in the findings."},
            {"role": "user", "content": f"Objective: {ctx.objective}\nComputed findings:\n{json.dumps(facts, indent=1)}"},
        ]
        result = await ctx.generate(messages, schema=ResearchNotes, purpose="research", temperature=0.3)
        notes: ResearchNotes = result.parsed
        findings = {**notes.model_dump(), "provider": result.provider, "model": result.model}
        return AgentResult.ok({"findings": findings,
                               "summary": f"{len(notes.possible_causes)} possible cause(s), {len(notes.checks)} check(s) "
                                          f"suggested by {result.model}.",
                               "disclaimer": "Model-generated interpretation; not verified against the data."},
                              findings_kind=FindingsKind.MODEL_GENERATED, metrics=_metrics(result))


_NUM = re.compile(r"(?<![\w.])-?\d+(?:[.,]\d+)?")


def unverified_numbers(narrative: str, facts: Any) -> list[str]:
    """Numbers in the narrative that match no number in the facts (as value, percent, or rounded)."""
    known: list[float] = []
    for token in _NUM.findall(json.dumps(facts)):
        try:
            known.append(float(token))
        except ValueError:
            pass

    def ok(x: float) -> bool:
        for k in known:
            for cand in (k, k * 100):
                if abs(cand - x) <= max(0.051, abs(cand) * 0.005):
                    return True
        return False

    bad = []
    for token in _NUM.findall(narrative):
        try:
            value = float(token.replace(",", ""))
        except ValueError:
            continue
        if not ok(value) and token not in bad:
            bad.append(token)
    return bad


ROLES = ("profile", "quality", "anomalies", "statistics", "verification", "risk", "research")


class ReportV1(ReportAgent):
    def __init__(self):
        super().__init__()
        self.description = ("Assembles the incident report: a computed facts section from upstream findings and, "
                            "when a model is available, a short narrative labelled model-generated with any "
                            "number it cannot trace to the facts listed.")
        self.capabilities = ["report_generation", "executive_reporting"]
        self.permitted_tools = ()
        self.timeout_s = 180.0
        self.input_schema = _schema([], **{r: OBJ for r in ROLES})
        self.output_schema = _schema(["facts", "narrative_status", "markdown", "summary"], title=STR, facts=OBJ,
                                     missing_sections=OBJ, narrative=NULLABLE_STR, narrative_status=STR,
                                     narrative_model=NULLABLE_STR, unverified_numbers=ARR, research=OBJ,
                                     markdown=STR, findings=OBJ, summary=STR)

    async def run(self, ctx) -> AgentResult:
        inputs = ctx.inputs
        facts = {r: inputs[r] for r in ROLES if r in inputs and r != "research"}
        missing = {r: ctx.unavailable_inputs.get(r, "not part of this plan") for r in ROLES if r not in inputs}
        if not facts:
            return AgentResult.fail(ErrorCode.INVALID_INPUT, "no computed findings to report", retryable=False)

        narrative = model = None
        status = "not requested"
        metrics = ExecutionMetrics()
        if ctx.llm is not None:
            messages = [
                {"role": "system", "content": "Write a 4-6 sentence incident summary for an engineering manager. "
                                              "Use ONLY the facts provided; copy numbers exactly; do not add causes, "
                                              "names or numbers that are not in the facts."},
                {"role": "user", "content": f"Objective: {ctx.objective}\nFacts:\n{json.dumps(facts, indent=1)}"},
            ]
            try:
                result = await ctx.generate(messages, purpose="report_narrative", temperature=0.2)
                narrative, model, status = result.text.strip(), result.model, "generated"
                metrics = _metrics(result)
            except EAOSError as exc:
                status = f"unavailable: {exc.message}"
        bad_numbers = unverified_numbers(narrative, facts) if narrative else []
        research = inputs.get("research")
        title = f"Incident analysis: {ctx.objective}"[:200]
        risk = facts.get("risk", {})
        verification = facts.get("verification", {})
        summary = (f"Risk {risk.get('overall', 'not assessed')}; "
                   f"{verification.get('confirmed', 'n/a')} confirmed anomaly(ies); narrative {status.split(':')[0]}.")
        markdown = self._markdown(title, facts, missing, narrative, status, model, bad_numbers, research)
        kind = FindingsKind.MIXED if (narrative or research) else FindingsKind.COMPUTED
        return AgentResult.ok({
            "title": title, "facts": facts, "missing_sections": missing,
            "narrative": narrative, "narrative_status": status, "narrative_model": model,
            "unverified_numbers": bad_numbers, "research": research or {}, "markdown": markdown,
            "findings": {"overall_risk": risk.get("overall"), "confirmed": verification.get("confirmed"),
                         "narrative_status": status},
            "summary": summary,
        }, findings_kind=kind, metrics=metrics)

    @staticmethod
    def _markdown(title, facts, missing, narrative, status, model, bad_numbers, research) -> str:
        lines = [f"# {title}", "", "## Computed findings", ""]
        labels = {"profile": "Dataset", "quality": "Data quality", "anomalies": "Outlier detection",
                  "statistics": "Statistics", "verification": "Verification", "risk": "Risk"}
        for role, label in labels.items():
            if role in facts:
                lines.append(f"### {label}")
                lines.append("```json")
                lines.append(json.dumps(facts[role], indent=1, default=str))
                lines.append("```")
        if missing:
            lines += ["", "Not included: " + "; ".join(f"{k} ({v})" for k, v in missing.items())]
        lines += ["", "## Model-generated interpretation (not verified against the data)", ""]
        if narrative:
            lines.append(f"_Narrative by {model}._")
            lines.append("")
            lines.append(narrative)
            if bad_numbers:
                lines += ["", f"**Numbers not found in the computed findings:** {', '.join(bad_numbers)}"]
        else:
            lines.append(f"Narrative {status}.")
        if research:
            lines += ["", f"### Research notes ({research.get('model', 'model')})", "", research.get("context", ""), "",
                      "Possible causes:"] + [f"- {c}" for c in research.get("possible_causes", [])] + \
                     ["", "Checks:"] + [f"- {c}" for c in research.get("checks", [])]
        return "\n".join(lines)
