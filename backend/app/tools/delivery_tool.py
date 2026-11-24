"""Software-delivery analytics: change risk (git), test reliability, DORA metrics, release gates."""
from __future__ import annotations

import re
import statistics
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

from app.tools.sre_tool import iso, parse_ts, read_csv

_TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|spec)(/|$)|(_test|\.test|\.spec|test_)[^/]*$", re.I)
_NUMSTAT = re.compile(r"^(\d+|-)\t(\d+|-)\t(.+)$")
_NOT_CODE = re.compile(r"\.(md|rst|txt|lock|json|ya?ml|toml|ini|cfg|csv|svg|png|jpe?g|gif)$|(^|/)(LICENSE|CHANGELOG)",
                       re.I)


def _is_code(path: str) -> bool:
    return not _is_test(path) and not _NOT_CODE.search(path)


def _is_test(path: str) -> bool:
    return bool(_TEST_PATH.search(path))


def _git_date(value: str) -> datetime:
    v = value.strip()
    try:
        return parse_ts(v)
    except ValueError:
        dt = parsedate_to_datetime(v if "," in v else v.replace("  ", " "))  # "Mon Oct 6 10:00:00 2026 +0530"
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _parse_git_default_date(value: str) -> datetime:
    # git's default format: "Tue Oct 6 10:00:00 2026 +0530"
    try:
        return datetime.strptime(value.strip(), "%a %b %d %H:%M:%S %Y %z")
    except ValueError:
        return _git_date(value)


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * q
    f, c = int(k), min(int(k) + 1, len(s) - 1)
    return round(s[f] + (s[c] - s[f]) * (k - f), 3)


class DeliveryTool:
    # ------------------------------------------------------------------ git churn
    @staticmethod
    def change_risk(numstat_text: str, large_change_lines: int = 400, wide_change_files: int = 10,
                    hotspot_top_share: float = 0.1) -> dict[str, Any]:
        if not numstat_text or not numstat_text.strip():
            raise ValueError("git log artifact is empty")
        commits: list[dict[str, Any]] = []
        cur: dict[str, Any] | None = None
        for line in numstat_text.splitlines():
            if line.startswith("commit "):
                cur = {"sha": line.split()[1][:12], "author": None, "date": None, "message": "", "files": []}
                commits.append(cur)
            elif cur is None:
                continue
            elif line.startswith("Author:"):
                cur["author"] = re.sub(r"\s*<.*>$", "", line[7:].strip())
            elif line.startswith("Date:"):
                cur["date"] = _parse_git_default_date(line[5:])
            elif line.startswith("    ") and not cur["message"]:
                cur["message"] = line.strip()
            else:
                m = _NUMSTAT.match(line)
                if m:
                    add = 0 if m[1] == "-" else int(m[1])
                    dele = 0 if m[2] == "-" else int(m[2])
                    path = m[3].strip()
                    if " => " in path:  # rename: keep the new path
                        path = re.sub(r"\{[^}]* => ([^}]*)\}", r"\1", path).split(" => ")[-1]
                    cur["files"].append({"path": path, "added": add, "deleted": dele, "binary": m[1] == "-"})
        commits = [c for c in commits if c["files"]]
        if not commits:
            raise ValueError("no commits with file statistics found; expected `git log --numstat` output")

        files: dict[str, dict[str, Any]] = defaultdict(lambda: {"commits": 0, "added": 0, "deleted": 0, "authors": set()})
        for c in commits:
            for f in c["files"]:
                s = files[f["path"]]
                s["commits"] += 1
                s["added"] += f["added"]
                s["deleted"] += f["deleted"]
                if c["author"]:
                    s["authors"].add(c["author"])
        ranked = sorted(((p, s["commits"] * (s["added"] + s["deleted"])) for p, s in files.items() if _is_code(p)),
                        key=lambda x: -x[1])
        n_hot = max(1, round(len(ranked) * hotspot_top_share)) if ranked else 0
        hotspot_paths = {p for p, score in ranked[:n_hot] if score > 0}
        hotspots = [{"path": p, "commits": files[p]["commits"], "churn": files[p]["added"] + files[p]["deleted"],
                     "score": score, "authors": len(files[p]["authors"])} for p, score in ranked[:10]]
        single_owner = sorted((p for p, s in files.items() if len(s["authors"]) == 1 and s["commits"] >= 3
                               and _is_code(p)), key=lambda p: -files[p]["commits"])

        risky = []
        for c in commits:
            churn = sum(f["added"] + f["deleted"] for f in c["files"])
            src = [f for f in c["files"] if _is_code(f["path"])]
            tests = [f for f in c["files"] if _is_test(f["path"])]
            flags = []
            if churn > large_change_lines:
                flags.append(f"large change ({churn} lines > {large_change_lines})")
            if len(c["files"]) > wide_change_files:
                flags.append(f"wide change ({len(c['files'])} files > {wide_change_files})")
            touched = sorted({f["path"] for f in src} & hotspot_paths)
            if touched:
                flags.append(f"touches hotspot(s): {', '.join(touched[:3])}")
            if src and not tests and churn > 50:
                flags.append("source changed without test changes")
            level = "high" if len(flags) >= 2 else "medium" if flags else "low"
            if flags:
                risky.append({"sha": c["sha"], "author": c["author"], "date": iso(c["date"]) if c["date"] else None,
                              "message": c["message"][:120], "files": len(c["files"]), "churn": churn,
                              "risk": level, "flags": flags})
        risky.sort(key=lambda r: ({"high": 0, "medium": 1}[r["risk"]], -r["churn"]))
        dates = [c["date"] for c in commits if c["date"]]
        return {
            "commits": len(commits), "authors": len({c["author"] for c in commits if c["author"]}),
            "files_changed": len(files), "window": {"start": iso(min(dates)), "end": iso(max(dates))} if dates else None,
            "total_churn": sum(s["added"] + s["deleted"] for s in files.values()),
            "hotspots": hotspots, "single_owner_files": single_owner[:15],
            "risky_commits": risky, "high_risk_commits": sum(1 for r in risky if r["risk"] == "high"),
            "method": {"scope": "hotspots, ownership and the no-test rule consider source files only (tests, docs, "
                                "configs and lock files excluded)",
                       "hotspot": f"commit count x churn per source file; top {int(hotspot_top_share * 100)}% are hotspots",
                       "risk": "flags: large change, wide change, touches hotspot, source without test changes "
                               "(>50 lines); 2+ flags = high, 1 = medium",
                       "single_owner": "non-test files with >= 3 commits, all by one author (knowledge concentration)"},
        }

    # ---------------------------------------------------------------------- tests
    @staticmethod
    def test_report(text: str, slow_top: int = 5) -> dict[str, Any]:
        if not text or not text.strip():
            raise ValueError("test artifact is empty")
        body = text.strip()
        if body.startswith("<"):
            return DeliveryTool._junit(body, slow_top)
        return DeliveryTool._history(body)

    @staticmethod
    def _junit(xml_text: str, slow_top: int) -> dict[str, Any]:
        if "<!ENTITY" in xml_text or "<!DOCTYPE" in xml_text:
            raise ValueError("XML with DTD/entities is not accepted")
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError as exc:
            raise ValueError(f"not valid JUnit XML: {exc}") from exc
        cases = []
        for tc in root.iter("testcase"):
            status, message = "passed", None
            for tag in ("failure", "error", "skipped"):
                el = tc.find(tag)
                if el is not None:
                    status = {"failure": "failed", "error": "error", "skipped": "skipped"}[tag]
                    message = (el.get("message") or (el.text or "").strip().splitlines()[0:1] or [None])[0]
                    break
            cases.append({"test": f"{tc.get('classname', '')}::{tc.get('name', '')}".strip(":"),
                          "status": status, "time_s": float(tc.get("time") or 0), "message": message})
        if not cases:
            raise ValueError("no <testcase> elements found")
        counts = Counter(c["status"] for c in cases)
        slow = sorted(cases, key=lambda c: -c["time_s"])[:slow_top]
        return {
            "format": "junit", "tests": len(cases), "passed": counts["passed"], "failed": counts["failed"],
            "errors": counts["error"], "skipped": counts["skipped"],
            "pass_rate": round(counts["passed"] / max(1, len(cases) - counts["skipped"]), 4),
            "failing_tests": [{"test": c["test"], "status": c["status"], "message": c["message"]}
                              for c in cases if c["status"] in ("failed", "error")],
            "slowest_tests": [{"test": c["test"], "time_s": c["time_s"]} for c in slow],
            "total_time_s": round(sum(c["time_s"] for c in cases), 3),
            "flaky_tests": None, "flaky_note": "flakiness needs run history (a test-history CSV), not one report",
            "method": {"pass_rate": "passed / (tests - skipped)"},
        }

    @staticmethod
    def _history(csv_text: str) -> dict[str, Any]:
        rows = read_csv(csv_text, ["build_id", "commit", "test", "status"])
        per_test: dict[str, dict[str, Any]] = defaultdict(lambda: {"runs": 0, "failed": 0, "by_commit": defaultdict(set)})
        builds = []
        for r in rows:
            st = r["status"].lower()
            st = {"pass": "passed", "fail": "failed", "error": "failed", "failure": "failed"}.get(st, st)
            if st not in ("passed", "failed", "skipped"):
                raise ValueError(f"unknown status '{r['status']}' for {r['test']}")
            if r["build_id"] not in builds:
                builds.append(r["build_id"])
            if st == "skipped":
                continue
            t = per_test[r["test"]]
            t["runs"] += 1
            t["failed"] += st == "failed"
            t["by_commit"][r["commit"]].add(st)
        latest = builds[-1]
        latest_failed = sorted({r["test"] for r in rows if r["build_id"] == latest and r["status"].lower() in
                                ("failed", "fail", "error", "failure")})
        flaky = []
        for name, t in per_test.items():
            commits = [c for c, s in t["by_commit"].items() if {"passed", "failed"} <= s]
            if commits:
                flaky.append({"test": name, "runs": t["runs"], "failures": t["failed"],
                              "failure_rate": round(t["failed"] / t["runs"], 4), "flipped_on_commits": len(commits)})
        flaky.sort(key=lambda f: (-f["flipped_on_commits"], -f["failure_rate"]))
        worst = sorted(({"test": n, "runs": t["runs"], "failures": t["failed"],
                         "failure_rate": round(t["failed"] / t["runs"], 4)} for n, t in per_test.items() if t["failed"]),
                       key=lambda x: -x["failure_rate"])[:10]
        total_runs = sum(t["runs"] for t in per_test.values())
        return {
            "format": "history", "builds": len(builds), "tests": len(per_test), "test_runs": total_runs,
            "failed": len(latest_failed), "errors": 0, "latest_build": latest, "failing_tests":
                [{"test": t, "status": "failed", "message": None} for t in latest_failed],
            "pass_rate": round(1 - sum(t["failed"] for t in per_test.values()) / max(1, total_runs), 4),
            "flaky_tests": flaky, "highest_failure_rates": worst,
            "method": {"flaky": "a test that both passed and failed on the same commit",
                       "failed": "tests failing in the latest build (build order as in the file)"},
        }

    # ----------------------------------------------------------------------- DORA
    @staticmethod
    def dora(deploys_text: str, incidents_text: str | None = None) -> dict[str, Any]:
        rows = read_csv(deploys_text, ["deploy_id", "service", "deployed_at", "status"])
        deploys = []
        for r in rows:
            st = r["status"].lower()
            if st not in ("success", "failed", "rolled_back"):
                raise ValueError(f"deploy {r['deploy_id']}: status must be success, failed or rolled_back")
            deploys.append({**r, "status": st, "_at": parse_ts(r["deployed_at"]),
                            "_commit": parse_ts(r["first_commit_at"]) if r.get("first_commit_at") else None,
                            "_incident": (r.get("caused_incident") or "").lower() in ("1", "true", "yes")})
        deploys.sort(key=lambda d: d["_at"])
        ok = [d for d in deploys if d["status"] == "success"]
        span_days = max(1.0, (deploys[-1]["_at"] - deploys[0]["_at"]).total_seconds() / 86400)
        per_day = len(ok) / span_days
        lead_h = [(d["_at"] - d["_commit"]).total_seconds() / 3600 for d in ok if d["_commit"]]
        failed = [d for d in deploys if d["status"] != "success" or d["_incident"]]
        cfr = len(failed) / len(deploys)
        per_service = {}
        for svc in sorted({d["service"] for d in deploys}):
            ds = [d for d in deploys if d["service"] == svc]
            fs = [d for d in ds if d["status"] != "success" or d["_incident"]]
            per_service[svc] = {"deployments": len(ds), "failed_changes": len(fs),
                                "change_failure_rate": round(len(fs) / len(ds), 4)}

        restore_h: list[float] = []
        restore_source = None
        if incidents_text:
            inc = read_csv(incidents_text, ["opened_at", "resolved_at"])
            restore_h = [(parse_ts(i["resolved_at"]) - parse_ts(i["opened_at"])).total_seconds() / 3600
                         for i in inc if i.get("resolved_at")]
            restore_source = "incidents: resolved_at - opened_at"
        else:
            by_svc: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for d in deploys:
                by_svc[d["service"]].append(d)
            for seq in by_svc.values():
                for i, d in enumerate(seq):
                    if d["status"] != "success":
                        nxt = next((x for x in seq[i + 1:] if x["status"] == "success"), None)
                        if nxt:
                            restore_h.append((nxt["_at"] - d["_at"]).total_seconds() / 3600)
            restore_source = "failed deploy -> next successful deploy of the same service"

        def band(value: float | None, cuts: list[tuple[float, str]], last: str) -> str | None:
            if value is None:
                return None
            for cut, name in cuts:
                if value <= cut:
                    return name
            return last

        lt50 = _pct(lead_h, 0.5)
        mttr = _pct(restore_h, 0.5)
        freq_band = ("elite" if per_day >= 1 else "high" if per_day >= 1 / 7 else "medium" if per_day >= 1 / 30
                     else "low")
        return {
            "window": {"start": iso(deploys[0]["_at"]), "end": iso(deploys[-1]["_at"]), "days": round(span_days, 2)},
            "deployments": len(deploys), "successful": len(ok), "services": sorted({d["service"] for d in deploys}),
            "deployment_frequency": {"per_day": round(per_day, 3), "per_week": round(per_day * 7, 2), "band": freq_band},
            "lead_time_hours": {"p50": lt50, "p90": _pct(lead_h, 0.9), "samples": len(lead_h),
                                "band": band(lt50, [(1, "elite"), (24 * 7, "high"), (24 * 30 * 6, "medium")], "low")},
            "per_service": per_service,
            "change_failure_rate": {"rate": round(cfr, 4), "failed_changes": len(failed),
                                    "band": band(cfr, [(0.15, "elite"), (0.30, "high"), (0.45, "medium")], "low")},
            "time_to_restore_hours": {"p50": mttr, "samples": len(restore_h), "source": restore_source,
                                      "band": band(mttr, [(1, "elite"), (24, "high"), (24 * 7, "medium")], "low")},
            "method": {"bands": "EAOS default policy modelled on the DORA performance clusters: frequency elite >= 1/day,"
                                " high >= 1/week, medium >= 1/month; lead time elite <= 1 h, high <= 1 week, medium "
                                "<= 6 months; change failure elite <= 15%, high <= 30%, medium <= 45%; restore elite "
                                "<= 1 h, high <= 1 day, medium <= 1 week",
                       "lead_time": "deployed_at - first_commit_at for successful deploys",
                       "change_failure": "deploys that failed, were rolled back, or caused an incident / all deploys"},
        }

    # ------------------------------------------------------------------ release gate
    @staticmethod
    def release_gate(evidence: dict[str, Any], policy: dict[str, Any] | None = None) -> dict[str, Any]:
        p = {"max_flaky_tests": 0, "max_medium_vulnerabilities": 5, "max_complex_functions": 5,
             "max_high_risk_commits": 2, "max_unpinned_dependencies": 0, **(policy or {})}
        gates: list[dict[str, Any]] = []

        def gate(name: str, blocking: bool, value: Any, threshold: str, passed: bool | None, source: str) -> None:
            gates.append({"gate": name, "blocking": blocking, "value": value, "threshold": threshold,
                          "result": "not_evaluated" if passed is None else "pass" if passed else "fail",
                          "evidence": source})

        tests, vulns, secrets = evidence.get("tests"), evidence.get("dependencies"), evidence.get("secrets")
        api, code, change = evidence.get("api"), evidence.get("code_quality"), evidence.get("change_risk")
        failing = None if tests is None else (tests.get("failed") or 0) + (tests.get("errors") or 0)
        gate("no failing tests", True, failing, "== 0", None if tests is None else failing == 0, "test reliability")
        flaky = None if tests is None or tests.get("flaky_tests") is None else len(tests["flaky_tests"])
        gate("flaky tests within limit", False, flaky, f"<= {p['max_flaky_tests']}",
             None if flaky is None else flaky <= p["max_flaky_tests"], "test history")
        if vulns is None or not vulns.get("advisories_checked"):
            gate("no critical/high vulnerabilities", True, None, "== 0", None, "dependency audit (needs advisories)")
            gate("medium vulnerabilities within limit", False, None, f"<= {p['max_medium_vulnerabilities']}", None,
                 "dependency audit (needs advisories)")
        else:
            sev = vulns.get("by_severity", {})
            ch = (sev.get("CRITICAL", 0) or 0) + (sev.get("HIGH", 0) or 0)
            gate("no critical/high vulnerabilities", True, ch, "== 0", ch == 0, "dependency audit")
            gate("medium vulnerabilities within limit", False, sev.get("MEDIUM", 0), f"<= {p['max_medium_vulnerabilities']}",
                 (sev.get("MEDIUM", 0) or 0) <= p["max_medium_vulnerabilities"], "dependency audit")
        unpinned = None if vulns is None else vulns.get("unpinned")
        gate("dependencies pinned", False, unpinned, f"<= {p['max_unpinned_dependencies']}",
             None if unpinned is None else unpinned <= p["max_unpinned_dependencies"], "dependency audit")
        s_count = None if secrets is None else secrets.get("findings")
        gate("no secrets in code", True, s_count, "== 0", None if s_count is None else s_count == 0, "secret scan")
        if api is None:
            gate("API changes versioned correctly", True, None, "breaking => major bump", None, "API contract diff")
        else:
            br = api.get("breaking", 0)
            ok = br == 0 or api.get("version_bump_declared") == "major"
            gate("API changes versioned correctly", True, br, "breaking => major bump", ok, "API contract diff")
        cx = None if code is None else code.get("complex_functions")
        gate("complexity within limit", False, cx, f"<= {p['max_complex_functions']}",
             None if cx is None else cx <= p["max_complex_functions"], "code quality")
        hr = None if change is None else change.get("high_risk_commits")
        gate("high-risk commits within limit", False, hr, f"<= {p['max_high_risk_commits']}",
             None if hr is None else hr <= p["max_high_risk_commits"], "change risk")

        blocking_fail = [g["gate"] for g in gates if g["blocking"] and g["result"] == "fail"]
        warn_fail = [g["gate"] for g in gates if not g["blocking"] and g["result"] == "fail"]
        missing = [g["gate"] for g in gates if g["result"] == "not_evaluated"]
        decision = "NO-GO" if blocking_fail else "GO-WITH-RISKS" if (warn_fail or missing) else "GO"
        return {"decision": decision, "blocking_failures": blocking_fail, "warnings": warn_fail,
                "not_evaluated": missing, "gates": gates, "policy": p,
                "method": "NO-GO if any blocking gate fails; GO-WITH-RISKS if a non-blocking gate fails or any gate "
                          "lacks evidence (missing evidence is never a pass); otherwise GO"}


def _mean(xs: list[float]) -> float | None:
    return statistics.fmean(xs) if xs else None
