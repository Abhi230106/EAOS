"""Production-reliability analytics: log mining, SLO / error budgets, change correlation.

All functions are deterministic, take artifact text, raise ``ValueError`` on unusable input
and return JSON-safe dicts that state their method.
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

# ----------------------------------------------------------------------------- time
_TS_FORMATS = ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S",
               "%Y-%m-%d %H:%M")


def parse_ts(value: str) -> datetime:
    v = value.strip().replace(",", ".")
    if v.endswith("Z"):
        v = v[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(v)
    except ValueError:
        for fmt in _TS_FORMATS:
            try:
                dt = datetime.strptime(v, fmt)
                break
            except ValueError:
                continue
        else:
            raise ValueError(f"unrecognised timestamp '{value}'") from None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def read_csv(text: str, required: list[str]) -> list[dict[str, str]]:
    if not text or not text.strip():
        raise ValueError("CSV is empty")
    rows = list(csv.DictReader(io.StringIO(text.strip())))
    if not rows:
        raise ValueError("CSV has no data rows")
    cols = {c.strip() for c in rows[0].keys()}
    missing = [c for c in required if c not in cols]
    if missing:
        raise ValueError(f"CSV is missing required column(s) {missing}; has {sorted(cols)}")
    return [{(k or "").strip(): (v or "").strip() for k, v in r.items()} for r in rows]


# ----------------------------------------------------------------------------- logs
_LEVELS = {"TRACE": "DEBUG", "DEBUG": "DEBUG", "INFO": "INFO", "NOTICE": "INFO", "WARN": "WARN", "WARNING": "WARN",
           "ERR": "ERROR", "ERROR": "ERROR", "CRITICAL": "ERROR", "FATAL": "ERROR", "SEVERE": "ERROR"}
_PLAIN = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?)\s+"
    r"\[?(?P<level>TRACE|DEBUG|INFO|NOTICE|WARN|WARNING|ERR|ERROR|CRITICAL|FATAL|SEVERE)\]?\s+"
    r"(?:\[(?P<svc1>[^\]]+)\]\s+|(?P<svc2>[A-Za-z][\w.\-]*)(?::|\s-)\s+)?"
    r"(?P<msg>.*)$", re.IGNORECASE)
_MASKS = [
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I), "<UUID>"),
    (re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"), "<EMAIL>"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b"), "<IP>"),
    (re.compile(r"\b0x[0-9a-f]+\b|\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{8,}\b", re.I), "<HEX>"),
    (re.compile(r"\"[^\"]*\"|'[^']*'"), "<STR>"),
    (re.compile(r"(?<![\w<])[-+]?\d+(?:\.\d+)?(?:ms|s|m|h|kb|mb|gb|%)?\b", re.I), "<NUM>"),
]


def template_of(message: str) -> str:
    t = message
    for rx, token in _MASKS:
        t = rx.sub(token, t)
    return re.sub(r"\s+", " ", t).strip()


def _parse_line(line: str) -> dict[str, Any] | None:
    s = line.strip()
    if s.startswith("{"):
        try:
            obj = json.loads(s)
        except ValueError:
            return None
        ts = obj.get("timestamp") or obj.get("ts") or obj.get("time") or obj.get("@timestamp")
        level = str(obj.get("level") or obj.get("severity") or obj.get("lvl") or "").upper()
        msg = obj.get("message") or obj.get("msg") or obj.get("event") or ""
        if not ts or level not in _LEVELS:
            return None
        return {"ts": parse_ts(str(ts)), "level": _LEVELS[level], "service": str(obj.get("service") or obj.get("logger") or
                                                                              obj.get("app") or "unknown"),
                "message": str(msg)}
    m = _PLAIN.match(s)
    if not m:
        return None
    return {"ts": parse_ts(m["ts"]), "level": _LEVELS[m["level"].upper()],
            "service": (m["svc1"] or m["svc2"] or "unknown").strip(), "message": m["msg"].strip()}


class SRETool:
    @staticmethod
    def analyze_logs(text: str, burst_sigma: float = 3.0, min_burst_errors: int = 3) -> dict[str, Any]:
        if not text or not text.strip():
            raise ValueError("log artifact is empty")
        records: list[dict[str, Any]] = []
        unparsed = continuation = 0
        for line in text.splitlines():
            if not line.strip():
                continue
            rec = _parse_line(line)
            if rec is None:
                if records and (line.startswith((" ", "\t")) or line.lstrip().startswith(("at ", "Traceback", "File ", "Caused by"))):
                    continuation += 1  # stack-trace line belonging to the previous record
                else:
                    unparsed += 1
                continue
            records.append(rec)
        if not records:
            raise ValueError("no log line matched a supported format (ISO timestamp + level, or JSON lines)")

        by_level = Counter(r["level"] for r in records)
        by_service: dict[str, Counter] = defaultdict(Counter)
        for r in records:
            by_service[r["service"]][r["level"]] += 1
        templates: dict[tuple[str, str], dict[str, Any]] = {}
        for r in records:
            key = (r["level"], template_of(r["message"]))
            t = templates.setdefault(key, {"level": r["level"], "template": key[1], "count": 0, "services": Counter(),
                                           "first_seen": r["ts"], "last_seen": r["ts"], "example": r["message"][:300]})
            t["count"] += 1
            t["services"][r["service"]] += 1
            t["first_seen"] = min(t["first_seen"], r["ts"])
            t["last_seen"] = max(t["last_seen"], r["ts"])

        def out(t: dict[str, Any]) -> dict[str, Any]:
            return {**t, "services": dict(t["services"].most_common()), "first_seen": iso(t["first_seen"]),
                    "last_seen": iso(t["last_seen"])}

        error_templates = sorted((t for t in templates.values() if t["level"] == "ERROR"), key=lambda t: -t["count"])
        warn_templates = sorted((t for t in templates.values() if t["level"] == "WARN"), key=lambda t: -t["count"])

        # per-minute error series over the whole log span, and bursts above mean + k*sigma
        start = min(r["ts"] for r in records).replace(second=0, microsecond=0)
        end = max(r["ts"] for r in records).replace(second=0, microsecond=0)
        minutes = int((end - start).total_seconds() // 60) + 1
        per_minute = [0] * minutes
        per_minute_by_tpl: list[Counter] = [Counter() for _ in range(minutes)]
        for r in records:
            if r["level"] == "ERROR":
                i = int((r["ts"].replace(second=0, microsecond=0) - start).total_seconds() // 60)
                per_minute[i] += 1
                per_minute_by_tpl[i][(r["service"], template_of(r["message"]))] += 1
        mean = statistics.fmean(per_minute)
        sd = statistics.pstdev(per_minute) if minutes > 1 else 0.0
        threshold = mean + burst_sigma * sd
        bursts: list[dict[str, Any]] = []
        i = 0
        while i < minutes:
            if per_minute[i] > threshold and per_minute[i] >= min_burst_errors:
                j = i
                while j + 1 < minutes and per_minute[j + 1] > threshold and per_minute[j + 1] >= min_burst_errors:
                    j += 1
                tpl = Counter()
                for k in range(i, j + 1):
                    tpl.update(per_minute_by_tpl[k])
                (svc, top_tpl), top_n = tpl.most_common(1)[0]
                bursts.append({"start": iso(start + timedelta(minutes=i)), "end": iso(start + timedelta(minutes=j + 1)),
                               "errors": sum(per_minute[i:j + 1]), "peak_per_minute": max(per_minute[i:j + 1]),
                               "service": svc, "top_template": top_tpl, "top_template_count": top_n})
                i = j + 1
            else:
                i += 1

        services = {s: {"records": sum(c.values()), "errors": c["ERROR"], "warnings": c["WARN"],
                        "error_rate": round(c["ERROR"] / sum(c.values()), 4)} for s, c in sorted(by_service.items())}
        return {
            "records": len(records), "unparsed_lines": unparsed, "continuation_lines": continuation,
            "time_range": {"start": iso(min(r["ts"] for r in records)), "end": iso(max(r["ts"] for r in records))},
            "by_level": dict(by_level), "by_service": services,
            "templates_total": len(templates),
            "top_error_templates": [out(t) for t in error_templates[:10]],
            "top_warning_templates": [out(t) for t in warn_templates[:5]],
            "errors_per_minute": {"mean": round(mean, 3), "stdev": round(sd, 3), "threshold": round(threshold, 3)},
            "error_bursts": bursts,
            "method": {"templates": "variable tokens masked (UUID, email, IP, hex, quoted, numbers with units)",
                       "bursts": f"minutes with errors > mean + {burst_sigma}·σ of the per-minute error count "
                                  f"and at least {min_burst_errors}; consecutive minutes merged"},
        }

    # ------------------------------------------------------------------------- SLO
    @staticmethod
    def slo_report(text: str, availability_target: float = 99.9, latency_target_ms: float = 300.0) -> dict[str, Any]:
        if not 50 < availability_target < 100:
            raise ValueError("availability_target must be a percentage between 50 and 100, e.g. 99.9")
        rows = read_csv(text, ["timestamp", "service", "requests", "errors"])
        lat_col = next((c for c in ("latency_p95_ms", "p95_ms", "latency_ms") if c in rows[0]), None)
        allowed = 1 - availability_target / 100
        series: dict[str, list[tuple[datetime, float, float, float | None]]] = defaultdict(list)
        for r in rows:
            req, err = float(r["requests"] or 0), float(r["errors"] or 0)
            if req < 0 or err < 0 or err > req:
                raise ValueError(f"invalid counts at {r['timestamp']} for {r['service']}: requests={req}, errors={err}")
            lat = float(r[lat_col]) if lat_col and r.get(lat_col) else None
            series[r["service"]].append((parse_ts(r["timestamp"]), req, err, lat))

        def window(points, end: datetime, span: timedelta) -> tuple[float, float]:
            sel = [(q, e) for t, q, e, _ in points if end - span < t <= end]
            return sum(q for q, _ in sel), sum(e for _, e in sel)

        services = {}
        for svc, points in sorted(series.items()):
            points.sort(key=lambda p: p[0])
            end = points[-1][0]
            req = sum(p[1] for p in points)
            err = sum(p[2] for p in points)
            err_rate = err / req if req else 0.0
            burn = {}
            for name, span in (("5m", 5), ("30m", 30), ("1h", 60), ("6h", 360)):
                q, e = window(points, end, timedelta(minutes=span))
                burn[name] = round((e / q) / allowed, 3) if q else None
            fast = (burn["1h"] or 0) >= 14.4 and (burn["5m"] or 0) >= 14.4
            slow = (burn["6h"] or 0) >= 6 and (burn["30m"] or 0) >= 6
            budget_used = err_rate / allowed
            lat_points = [(q, lat) for _, q, _, lat in points if lat is not None]
            lat_ok = None
            if lat_points:
                ok_req = sum(q for q, lat in lat_points if lat <= latency_target_ms)
                lat_ok = round(ok_req / sum(q for q, _ in lat_points), 6) if sum(q for q, _ in lat_points) else None
            onset = next((t for t, q, e, _ in points if q and (e / q) >= 14.4 * allowed), None)
            status = ("breached" if budget_used >= 1 or fast else "at_risk" if budget_used >= 0.5 or slow else "healthy")
            services[svc] = {
                "requests": int(req), "errors": int(err), "availability_pct": round(100 * (1 - err_rate), 4),
                "error_budget_consumed_pct": round(100 * budget_used, 2), "burn_rates": burn,
                "alerts": {"page_fast_burn": fast, "page_slow_burn": slow},
                "latency_target_met_share": lat_ok, "status": status,
                "incident_onset": iso(onset) if onset else None,
                "window": {"start": iso(points[0][0]), "end": iso(end), "intervals": len(points)},
            }
        breached = [s for s, v in services.items() if v["status"] == "breached"]
        return {
            "targets": {"availability_pct": availability_target, "latency_ms": latency_target_ms,
                        "latency_column": lat_col},
            "services": services, "breached": breached,
            "at_risk": [s for s, v in services.items() if v["status"] == "at_risk"],
            "method": {
                "error_budget": "consumed = observed error rate / (1 - target) over the data window",
                "burn_rate": "window error rate / (1 - target), windows ending at the last data point",
                "alerts": "page if 1h and 5m burn >= 14.4, or 6h and 30m burn >= 6 (Google SRE Workbook, ch. 5)",
                "status": "breached if budget >= 100% or fast-burn page; at_risk if budget >= 50% or slow-burn page",
                "incident_onset": "first interval whose error rate >= 14.4 x the allowed error rate",
                "latency": "share of requests in intervals whose latency column <= target",
            },
        }

    # ------------------------------------------------------------------ correlation
    @staticmethod
    def correlate_changes(changes_text: str, incidents: list[dict[str, Any]], lookback_min: int = 120,
                          clock_skew_min: int = 2, dependencies: dict[str, list[str]] | None = None) -> dict[str, Any]:
        rows = read_csv(changes_text, ["timestamp", "service", "change_id"])
        deps = dependencies or {}
        changes = [{**r, "_ts": parse_ts(r["timestamp"])} for r in rows]
        results = []
        for inc in incidents:
            svc, onset = inc.get("service"), parse_ts(str(inc["onset"]))
            related = {svc, *deps.get(svc or "", [])}
            cands = []
            for c in changes:
                delta = (onset - c["_ts"]).total_seconds() / 60
                if not (-clock_skew_min <= delta <= lookback_min):
                    continue
                same = c["service"] == svc
                upstream = c["service"] in related and not same
                strength = ("strong" if same and delta <= 30 else
                            "moderate" if same or (upstream and delta <= 30) else "weak")
                cands.append({"change_id": c["change_id"], "service": c["service"], "timestamp": iso(c["_ts"]),
                              "minutes_before_onset": round(delta, 1), "type": c.get("type") or None,
                              "author": c.get("author") or None, "description": c.get("description") or None,
                              "same_service": same, "dependency_of_service": upstream, "strength": strength})
            order = {"strong": 0, "moderate": 1, "weak": 2}
            cands.sort(key=lambda x: (order[x["strength"]], not x["same_service"], x["minutes_before_onset"]))
            results.append({"service": svc, "onset": iso(onset), "source": inc.get("source"),
                            "candidates": cands, "top_candidate": cands[0]["change_id"] if cands else None})
        return {
            "incidents": results,
            "method": {"window": f"changes from {lookback_min} min before onset to {clock_skew_min} min after "
                                 "(clock skew)",
                       "strength": "strong: same service and <= 30 min before onset; moderate: same service, or a "
                                   "declared dependency <= 30 min; weak: anything else in the window",
                       "caveat": "temporal correlation ranks candidates for investigation; it does not prove cause"},
        }


def _finite(x: float) -> float | None:
    return None if math.isnan(x) or math.isinf(x) else x
