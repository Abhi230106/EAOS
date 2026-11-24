"""Engineering-effectiveness, cost, capacity and compliance agents."""
from __future__ import annotations

from app.agents.base import BaseAgent
from app.agents.common import ARR, ARTIFACT, NUM, STANDARD_OUTPUT, STR, call_tool, done, pick_source, schema


class DoraMetricsAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            "agent-dora-metrics", "DORA Metrics Analyst",
            "Computes the four DORA delivery metrics from deployment history (and incidents if given): deployment "
            "frequency, lead time for changes, change failure rate and time to restore, each with a performance band.",
            ["dora_metrics", "delivery_performance"],
            permitted_tools=("delivery_tool",), input_schema=schema(source=ARTIFACT, incidents=ARTIFACT),
            output_schema=STANDARD_OUTPUT)

    async def run(self, ctx):
        name, text = pick_source(ctx, "deployments.csv", ["deployments*.csv", "deploys*.csv"])
        inc_name = ctx.inputs.get("incidents") or ("incidents.csv" if "incidents.csv" in ctx.artifacts else None)
        r = await call_tool(ctx, "delivery_tool", "dora", deploys_text=text,
                            incidents_text=ctx.artifact(inc_name) if inc_name else None)
        f = {"artifact": name, "deployments": r["deployments"], "window_days": r["window"]["days"],
             "deployment_frequency": r["deployment_frequency"], "lead_time_hours": r["lead_time_hours"],
             "change_failure_rate": r["change_failure_rate"], "time_to_restore_hours": r["time_to_restore_hours"],
             "per_service": r["per_service"],
             "worst_service": max(r["per_service"].items(), key=lambda kv: kv[1]["change_failure_rate"])[0]}
        summary = (f"Deploys {r['deployment_frequency']['per_week']}/week ({r['deployment_frequency']['band']}), lead "
                   f"time p50 {r['lead_time_hours']['p50']} h ({r['lead_time_hours']['band']}), change failure rate "
                   f"{r['change_failure_rate']['rate']:.1%} ({r['change_failure_rate']['band']}), time to restore p50 "
                   f"{r['time_to_restore_hours']['p50']} h ({r['time_to_restore_hours']['band']}).")
        return done(f, summary, r)


class FinOpsAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            "agent-finops", "Cloud Cost (FinOps) Analyst",
            "Analyses a cloud billing export: cost by service and team, unallocated share, daily spend anomalies "
            "(median/MAD), period-over-period changes and idle resources (cost with zero usage).",
            ["cloud_cost_analysis", "cost_anomaly_detection", "finops"],
            permitted_tools=("finops_tool",), input_schema=schema(source=ARTIFACT), output_schema=STANDARD_OUTPUT)

    async def run(self, ctx):
        name, text = pick_source(ctx, "billing.csv", ["billing*.csv", "*cost*.csv"])
        r = await call_tool(ctx, "finops_tool", "cost_report", text=text)
        top_change = r["period_change"][0] if r["period_change"] else None
        f = {"artifact": name, "period": r["period"], "total_cost": r["total_cost"],
             "top_services": dict(list(r["by_service"].items())[:5]), "unallocated_share": r["unallocated_share"],
             "anomalous_days": [a["date"] for a in r["daily_anomalies"]], "idle_cost": r["idle_cost"],
             "largest_change": top_change}
        summary = (f"${r['total_cost']:,.2f} over {r['period']['days']} days; {len(r['daily_anomalies'])} anomalous "
                   f"day(s); {r['unallocated_share']:.1%} unallocated; idle resources ${r['idle_cost']:,.2f}"
                   + (f"; biggest change: {top_change['service']} {top_change['change_pct']}%" if top_change and
                      top_change["change_pct"] is not None else "") + ".")
        return done(f, summary, r)


class CapacityPlannerAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            "agent-capacity-planner", "Capacity Planner",
            "Fits a linear trend per resource to utilisation history and forecasts days until a threshold "
            "(default 85%) with a range from the residuals; refuses to forecast when the trend is unreliable.",
            ["capacity_forecasting", "trend_analysis"],
            permitted_tools=("finops_tool",), input_schema=schema(source=ARTIFACT, threshold_pct=NUM),
            output_schema=STANDARD_OUTPUT)

    async def run(self, ctx):
        name, text = pick_source(ctx, "utilization.csv", ["utilization*.csv", "*capacity*.csv"])
        r = await call_tool(ctx, "finops_tool", "capacity_forecast", text=text,
                            threshold_pct=float(ctx.inputs.get("threshold_pct", 85)))
        f = {"artifact": name, "threshold_pct": r["threshold_pct"], "within_30_days": r["within_30_days"],
             "forecasts": {k: {"trend": v["trend"], "days_to_threshold": (v["forecast"] or {}).get("days_to_threshold"),
                               "latest": v["latest"]} for k, v in r["resources"].items()}}
        soon = ", ".join(f"{k} in ~{r['resources'][k]['forecast']['days_to_threshold']} d" for k in r["within_30_days"])
        summary = (f"{len(r['resources'])} resource(s); {len(r['within_30_days'])} reach {r['threshold_pct']}% within "
                   f"30 days" + (f": {soon}." if soon else "."))
        return done(f, summary, r)


class AccessReviewerAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            "agent-access-reviewer", "Access Reviewer",
            "Audits an identity/IAM export: dormant accounts, privileged accounts without MFA, separation-of-duties "
            "conflicts, terminated employees with active accounts and privileged service accounts.",
            ["access_review", "iam_audit", "compliance_check"],
            permitted_tools=("security_tool",),
            input_schema=schema(source=ARTIFACT, as_of=STR, dormant_days=NUM, privileged_roles=ARR, sod_conflicts=ARR),
            output_schema=STANDARD_OUTPUT)

    async def run(self, ctx):
        name, text = pick_source(ctx, "iam_users.csv", ["iam*.csv", "*users*.csv"])
        r = await call_tool(ctx, "security_tool", "access_review", text=text, as_of=ctx.inputs.get("as_of"),
                            dormant_days=int(ctx.inputs.get("dormant_days", 90)),
                            privileged_roles=ctx.inputs.get("privileged_roles"),
                            sod_conflicts=ctx.inputs.get("sod_conflicts"))
        c = r["counts"]
        f = {"artifact": name, "accounts": r["accounts"], "active_accounts": r["active_accounts"], "as_of": r["as_of"],
             "counts": c, "privileged_without_mfa": [x["user"] for x in r["privileged_without_mfa"]],
             "sod_violations": [f"{x['user']}: {' + '.join(x['conflict'])}" for x in r["sod_violations"]],
             "terminated_but_active": [x["user"] for x in r["terminated_but_active"]]}
        summary = (f"{r['active_accounts']} active accounts: {c['dormant']} dormant, {c['privileged_without_mfa']} "
                   f"privileged without MFA, {c['sod_violations']} SoD conflict(s), {c['terminated_but_active']} "
                   f"terminated but active.")
        return done(f, summary, r)

