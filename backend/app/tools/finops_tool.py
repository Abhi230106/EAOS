"""Cloud cost (FinOps) and capacity analytics. Deterministic; methods stated in every result."""
from __future__ import annotations

import math
import statistics
from collections import defaultdict
from datetime import timedelta
from typing import Any

from app.tools.sre_tool import iso, parse_ts, read_csv


def _money(x: float) -> float:
    return round(x, 2)


class FinOpsTool:
    @staticmethod
    def cost_report(text: str, anomaly_threshold: float = 3.5) -> dict[str, Any]:
        rows = read_csv(text, ["date", "service", "cost_usd"])
        recs = []
        for r in rows:
            try:
                cost = float(r["cost_usd"])
            except ValueError as exc:
                raise ValueError(f"cost_usd '{r['cost_usd']}' is not a number") from exc
            usage = r.get("usage_quantity")
            recs.append({"day": parse_ts(r["date"]).date(), "service": r["service"], "team": r.get("team") or "",
                         "resource": r.get("resource_id") or "", "cost": cost,
                         "usage": float(usage) if usage not in (None, "") else None})
        total = sum(x["cost"] for x in recs)
        if total <= 0:
            raise ValueError("total cost is zero; nothing to analyse")
        by_service: dict[str, float] = defaultdict(float)
        by_team: dict[str, float] = defaultdict(float)
        daily: dict[Any, float] = defaultdict(float)
        for x in recs:
            by_service[x["service"]] += x["cost"]
            by_team[x["team"] or "(unallocated)"] += x["cost"]
            daily[x["day"]] += x["cost"]
        days = sorted(daily)
        series = [daily[d] for d in days]
        med = statistics.median(series)
        mad = statistics.median([abs(v - med) for v in series]) if len(series) > 1 else 0.0
        anomalies = []
        if mad > 0:
            for d, v in zip(days, series):
                mz = 0.6745 * (v - med) / mad
                if abs(mz) >= anomaly_threshold:
                    top = max(((s, sum(x["cost"] for x in recs if x["day"] == d and x["service"] == s))
                               for s in by_service), key=lambda t: t[1])
                    anomalies.append({"date": d.isoformat(), "cost": _money(v), "typical": _money(med),
                                      "modified_z": round(mz, 2), "largest_service_that_day": top[0]})
        # period over period: first half vs second half of the covered days
        mid = days[0] + (days[-1] - days[0]) / 2
        first = defaultdict(float)
        second = defaultdict(float)
        for x in recs:
            (first if x["day"] <= mid else second)[x["service"]] += x["cost"]
        n1 = sum(1 for d in days if d <= mid) or 1
        n2 = sum(1 for d in days if d > mid) or 1
        changes = []
        for s in by_service:
            a, b = first[s] / n1, second[s] / n2  # average daily cost per half
            changes.append({"service": s, "daily_avg_first_half": _money(a), "daily_avg_second_half": _money(b),
                            "change_pct": round(100 * (b - a) / a, 1) if a else None, "change_per_day": _money(b - a)})
        changes.sort(key=lambda c: -abs(c["change_per_day"]))
        idle = defaultdict(float)
        for x in recs:
            if x["usage"] == 0 and x["cost"] > 0 and x["resource"]:
                idle[(x["resource"], x["service"])] += x["cost"]
        unalloc = by_team.get("(unallocated)", 0.0)
        return {
            "period": {"start": days[0].isoformat(), "end": days[-1].isoformat(), "days": len(days)},
            "total_cost": _money(total), "daily_average": _money(total / len(days)),
            "by_service": {k: _money(v) for k, v in sorted(by_service.items(), key=lambda kv: -kv[1])},
            "by_team": {k: _money(v) for k, v in sorted(by_team.items(), key=lambda kv: -kv[1])},
            "unallocated_share": round(unalloc / total, 4),
            "daily_anomalies": anomalies, "period_change": changes[:10],
            "idle_resources": [{"resource": r, "service": s, "cost": _money(c)}
                               for (r, s), c in sorted(idle.items(), key=lambda kv: -kv[1])][:20],
            "idle_cost": _money(sum(idle.values())),
            "method": {"anomalies": f"daily total with |modified z| >= {anomaly_threshold} (median/MAD)",
                       "period_change": "average daily cost, first half vs second half of the period",
                       "idle": "resources with cost > 0 on days whose usage_quantity is 0",
                       "unallocated": "cost rows without a team"},
        }

    @staticmethod
    def capacity_forecast(text: str, threshold_pct: float = 85.0, min_points: int = 5,
                          min_r2: float = 0.5) -> dict[str, Any]:
        rows = read_csv(text, ["timestamp", "resource", "utilization_pct"])
        series: dict[str, list[tuple[Any, float]]] = defaultdict(list)
        for r in rows:
            series[r["resource"]].append((parse_ts(r["timestamp"]), float(r["utilization_pct"])))
        results = {}
        for res, pts in sorted(series.items()):
            pts.sort(key=lambda p: p[0])
            t0 = pts[0][0]
            xs = [(t - t0).total_seconds() / 86400 for t, _ in pts]
            ys = [v for _, v in pts]
            n = len(pts)
            out: dict[str, Any] = {"points": n, "latest": round(ys[-1], 2), "latest_at": iso(pts[-1][0])}
            if n < min_points or max(xs) == 0:
                results[res] = {**out, "trend": "insufficient data", "forecast": None}
                continue
            mx, my = statistics.fmean(xs), statistics.fmean(ys)
            sxx = sum((x - mx) ** 2 for x in xs)
            slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
            intercept = my - slope * mx
            fit = [intercept + slope * x for x in xs]
            ss_res = sum((y - f) ** 2 for y, f in zip(ys, fit))
            ss_tot = sum((y - my) ** 2 for y in ys)
            r2 = 1 - ss_res / ss_tot if ss_tot else 0.0
            sd = math.sqrt(ss_res / (n - 2)) if n > 2 else 0.0
            now_x = xs[-1]
            fitted_now = intercept + slope * now_x
            out.update({"slope_pct_per_day": round(slope, 4), "r2": round(r2, 3), "residual_sd": round(sd, 3),
                        "fitted_now": round(fitted_now, 2)})
            if ys[-1] >= threshold_pct:
                results[res] = {**out, "trend": "above threshold now", "forecast": {"days_to_threshold": 0}}
                continue
            if slope <= 0 or r2 < min_r2:
                results[res] = {**out, "trend": "no reliable upward trend" if slope > 0 else "flat or decreasing",
                                "forecast": None}
                continue
            days = (threshold_pct - fitted_now) / slope
            early = max(0.0, (threshold_pct - (fitted_now + 1.96 * sd)) / slope)
            late = (threshold_pct - (fitted_now - 1.96 * sd)) / slope
            when = pts[-1][0] + timedelta(days=days)
            results[res] = {**out, "trend": "rising", "forecast": {
                "days_to_threshold": round(days, 1), "range_days": [round(early, 1), round(late, 1)],
                "estimated_date": iso(when)[:10]}}
        urgent = sorted((r for r, v in results.items() if v["forecast"] and v["forecast"]["days_to_threshold"] <= 30),
                        key=lambda r: results[r]["forecast"]["days_to_threshold"])
        return {"threshold_pct": threshold_pct, "resources": results, "within_30_days": urgent,
                "method": f"ordinary least squares per resource (x = days); forecast only if slope > 0, R² >= {min_r2} "
                          f"and >= {min_points} points; range from ±1.96·residual SD around the current fitted value"}
