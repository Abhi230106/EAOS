"""Production-reliability agents: Log Intelligence, SLO & Error Budget, Change Correlation, Postmortem."""
from __future__ import annotations

import json
from typing import Any

from app.agents.base import BaseAgent
from app.agents.common import (
    ARR, ARTIFACT, findings_from, NUM, OBJ, STANDARD_OUTPUT, STR, LLMHealthMixin, call_tool, done, llm_metrics, pick_source, schema,
)
from app.agents.incident import unverified_numbers
from app.contracts.enums import FindingsKind, RuntimeType
from app.core.errors import EAOSError, ErrorCode


class LogIntelligenceAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            "agent-log-intelligence", "Log Intelligence Agent",
            "Parses application logs (ISO-timestamped or JSON lines), mines message templates by masking variable "
            "tokens, ranks error templates and detects error bursts (minutes above mean + 3 sigma).",
            ["log_parsing", "log_pattern_mining", "error_analysis"],
            permitted_tools=("sre_tool",), input_schema=schema(source=ARTIFACT), output_schema=STANDARD_OUTPUT)

    async def run(self, ctx):
        name, text = pick_source(ctx, "app.log", ["*.log"])
        r = await call_tool(ctx, "sre_tool", "analyze_logs", text=text)
        bursts = r["error_bursts"]
        findings = {"artifact": name, "records": r["records"], "by_level": r["by_level"],
                    "time_range": r["time_range"], "error_templates": len(r["top_error_templates"]),
                    "top_error": r["top_error_templates"][0]["template"] if r["top_error_templates"] else None,
                    "error_bursts": [{"service": b["service"], "start": b["start"], "end": b["end"],
                                      "errors": b["errors"], "top_template": b["top_template"]} for b in bursts]}
        ctx.emit("logs parsed", records=r["records"], bursts=len(bursts))
        summary = (f"{r['records']} log records, {r['by_level'].get('ERROR', 0)} errors in "
                   f"{len(r['top_error_templates'])} error template(s); {len(bursts)} error burst(s)"
                   + (f", first at {bursts[0]['start']} in {bursts[0]['service']}." if bursts else "."))
        return done(findings, summary, r)


class SLOAnalystAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            "agent-slo-analyst", "SLO & Error-Budget Analyst",
            "Computes per-service availability, latency-target compliance, error budget consumed and multi-window "
            "burn rates (Google SRE Workbook alert thresholds) from request metrics.",
            ["slo_compliance", "error_budget_analysis", "burn_rate_alerting"],
            permitted_tools=("sre_tool",),
            input_schema=schema(source=ARTIFACT, availability_target=NUM, latency_target_ms=NUM),
            output_schema=STANDARD_OUTPUT)

    async def run(self, ctx):
        name, text = pick_source(ctx, "requests.csv", ["requests*.csv", "*slo*.csv"])
        r = await call_tool(ctx, "sre_tool", "slo_report", text=text,
                            availability_target=float(ctx.inputs.get("availability_target", 99.9)),
                            latency_target_ms=float(ctx.inputs.get("latency_target_ms", 300)))
        svcs = r["services"]
        findings = {"artifact": name, "targets": r["targets"], "breached": r["breached"], "at_risk": r["at_risk"],
                    "services": {s: {k: v[k] for k in ("availability_pct", "error_budget_consumed_pct", "status",
                                                        "incident_onset", "alerts")} for s, v in svcs.items()},
                    "incident_onsets": [{"service": s, "onset": v["incident_onset"]} for s, v in svcs.items()
                                        if v["incident_onset"]]}
        worst = max(svcs.items(), key=lambda kv: kv[1]["error_budget_consumed_pct"])
        summary = (f"{len(r['breached'])} of {len(svcs)} service(s) breached the {r['targets']['availability_pct']}% "
                   f"SLO; worst: {worst[0]} at {worst[1]['availability_pct']}% availability, "
                   f"{worst[1]['error_budget_consumed_pct']}% of error budget consumed.")
        return done(findings, summary, r)


class ChangeCorrelationAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            "agent-change-correlator", "Change Correlation Agent",
            "Ranks deployments and config changes as candidate causes of an incident by service match and time before "
            "onset (onsets from SLO breaches and/or log error bursts). Correlation, not proof.",
            ["root_cause_analysis", "change_correlation"],
            permitted_tools=("sre_tool",),
            input_schema=schema(source=ARTIFACT, log_findings=findings_from("log_pattern_mining"),
                                slo_findings=findings_from("slo_compliance"), incidents=ARR, dependencies=OBJ,
                                lookback_min=NUM),
            output_schema=STANDARD_OUTPUT)

    async def run(self, ctx):
        incidents: list[dict[str, Any]] = list(ctx.inputs.get("incidents") or [])
        for o in (ctx.inputs.get("slo_findings") or {}).get("incident_onsets", []):
            incidents.append({"service": o["service"], "onset": o["onset"], "source": "SLO fast-burn onset"})
        seen = {i["service"] for i in incidents}
        for b in (ctx.inputs.get("log_findings") or {}).get("error_bursts", []):
            if b["service"] not in seen:  # SLO onset is the better signal when both exist
                incidents.append({"service": b["service"], "onset": b["start"], "source": "log error burst"})
                seen.add(b["service"])
        if not incidents:
            raise EAOSError(ErrorCode.INVALID_INPUT, "no incident onset: give 'incidents', or SLO / log findings "
                            "with a breach or error burst", retryable=False)
        name, text = pick_source(ctx, "deploys.csv", ["deploys*.csv", "changes*.csv"])
        r = await call_tool(ctx, "sre_tool", "correlate_changes", changes_text=text, incidents=incidents,
                            lookback_min=int(ctx.inputs.get("lookback_min", 120)),
                            dependencies=ctx.inputs.get("dependencies"))
        findings = {"artifact": name, "incidents": [
            {"service": i["service"], "onset": i["onset"], "source": i["source"], "top_candidate": i["top_candidate"],
             "candidates": i["candidates"][:5]} for i in r["incidents"]], "caveat": r["method"]["caveat"]}
        top = [i for i in r["incidents"] if i["candidates"]]
        summary = ("; ".join(f"{i['service']}: top candidate {i['candidates'][0]['change_id']} "
                             f"({i['candidates'][0]['strength']}, {i['candidates'][0]['minutes_before_onset']} min "
                             f"before onset)" for i in top) or "No changes in the look-back window of any incident.")
        return done(findings, summary, r)


class PostmortemWriterAgent(LLMHealthMixin, BaseAgent):
    def __init__(self):
        super().__init__(
            "agent-postmortem-writer", "Postmortem Writer",
            "Drafts a blameless postmortem: a computed timeline, impact and candidate causes from upstream findings, "
            "plus a model-written summary and suggested actions, labelled and number-checked.",
            ["postmortem_drafting", "incident_documentation"],
            runtime_type=RuntimeType.LLM, timeout_s=240,
            input_schema=schema(log_findings=findings_from("log_pattern_mining"),
                                slo_findings=findings_from("slo_compliance"),
                                correlation_findings=findings_from("change_correlation")),
            output_schema=schema(["findings", "summary", "timeline"], findings=OBJ, summary=STR, timeline=ARR,
                                 impact=OBJ, narrative={"type": ["string", "null"]}, narrative_status=STR,
                                 unverified_numbers=ARR, markdown=STR))

    async def run(self, ctx):
        logs = ctx.inputs.get("log_findings") or {}
        slo = ctx.inputs.get("slo_findings") or {}
        corr = ctx.inputs.get("correlation_findings") or {}
        if not (logs or slo or corr):
            raise EAOSError(ErrorCode.INVALID_INPUT, "no findings to write a postmortem from", retryable=False)
        timeline: list[dict[str, Any]] = []
        for inc in corr.get("incidents", []):
            for c in inc.get("candidates", [])[:3]:
                timeline.append({"at": c["timestamp"], "event": f"change {c['change_id']} on {c['service']}"
                                 + (f" ({c['description']})" if c.get("description") else ""), "source": "changes"})
        for b in logs.get("error_bursts", []):
            timeline.append({"at": b["start"], "event": f"error burst begins in {b['service']}: {b['top_template']}",
                             "source": "logs"})
            timeline.append({"at": b["end"], "event": f"error burst ends in {b['service']} ({b['errors']} errors)",
                             "source": "logs"})
        for o in slo.get("incident_onsets", []):
            timeline.append({"at": o["onset"], "event": f"{o['service']} error rate crosses the fast-burn threshold",
                             "source": "SLO"})
        timeline.sort(key=lambda e: e["at"])
        impact = {"breached_services": slo.get("breached", []),
                  "services": {s: {"availability_pct": v["availability_pct"],
                                   "error_budget_consumed_pct": v["error_budget_consumed_pct"]}
                               for s, v in (slo.get("services") or {}).items() if s in slo.get("breached", [])},
                  "log_errors": (logs.get("by_level") or {}).get("ERROR")}
        causes = [{"service": i["service"], "top_candidate": i.get("top_candidate")} for i in corr.get("incidents", [])]
        facts = {"timeline": timeline, "impact": impact, "candidate_causes": causes,
                 "caveat": corr.get("caveat")}

        narrative, model, status, metrics = None, None, "not requested", None
        if ctx.llm is not None:
            try:
                res = await ctx.generate([
                    {"role": "system", "content": "You write blameless incident postmortems. Using ONLY the facts "
                     "given, write: a 3-5 sentence summary, then 3-5 suggested follow-up actions as a list. Copy numbers "
                     "and identifiers exactly. Say 'candidate cause', never claim a cause is proven."},
                    {"role": "user", "content": f"Facts:\n{json.dumps(facts, indent=1)}"}],
                    purpose="postmortem", temperature=0.2)
                narrative, model, status, metrics = res.text.strip(), res.model, "generated", llm_metrics(res)
            except EAOSError as exc:
                status = f"unavailable: {exc.message}"
        bad = unverified_numbers(narrative, facts) if narrative else []
        lines = ["# Incident postmortem (draft)", "", "## Timeline (computed)", ""]
        lines += [f"- `{e['at']}` — {e['event']} _({e['source']})_" for e in timeline] or ["- (no timed events)"]
        lines += ["", "## Impact (computed)", "", "```json", json.dumps(impact, indent=1), "```",
                  "", "## Candidate causes (computed, correlation not proof)", ""]
        lines += [f"- {c['service']}: {c['top_candidate'] or 'no change in window'}" for c in causes] or ["- none"]
        lines += ["", "## Summary and actions (model-generated, verify before publishing)", "",
                  narrative or f"Narrative {status}."]
        if bad:
            lines += ["", f"**Numbers not found in the computed facts:** {', '.join(bad)}"]
        out = {"findings": {"events": len(timeline), "breached_services": impact["breached_services"],
                            "candidate_causes": causes, "narrative_status": status},
               "summary": f"Postmortem draft with {len(timeline)} timeline event(s); narrative {status.split(':')[0]}.",
               "timeline": timeline, "impact": impact, "narrative": narrative, "narrative_status": status,
               "narrative_model": model, "unverified_numbers": bad, "markdown": "\n".join(lines)}
        from app.contracts.agent import AgentResult
        return AgentResult.ok(out, findings_kind=FindingsKind.MIXED if narrative else FindingsKind.COMPUTED,
                              metrics=metrics)
