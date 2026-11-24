"""EAOS evaluation harness: runs the scenarios against a live stack and measures what it finds.

    python -m evaluation.run                       # full evaluation (needs the stack; LLM parts need Ollama)
    python -m evaluation.run --seeds 2 --no-llm    # quick: computed checks and rule planner only

Phases (each result is measured in this invocation; nothing is copied from earlier runs):
1. detection   every bundle, planned by the rule planner, on the committed samples (seed 0) and on fresh
               bundles generated with other noise seeds; checked against truth.py
2. planning    each bundle's objective plus three rewordings, planned by the rule and by the LLM planner
3. llm_e2e     each bundle's objective planned by the LLM and executed; same checks as detection
4. faults      bundles with a removed or corrupted artifact; checked against the expected behaviour
Results go to evaluation/results/<UTC timestamp>/ as results.json and report.md.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import platform
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from evaluation.cases import FAULTS, REWORDINGS, plan_metrics
from evaluation.client import ROOT, ApiError, Client, load_key
from evaluation.report import render
from evaluation.truth import TRUTH, evaluate, run_timing

BUNDLES = ROOT / "samples" / "bundles"


def log(msg: str) -> None:
    print(msg, flush=True)


def load_bundles(folder: Path) -> dict[str, dict]:
    out = {}
    for d in sorted(p for p in folder.iterdir() if (p / "bundle.json").exists()):
        meta = json.loads((d / "bundle.json").read_text(encoding="utf-8"))
        arts = {p.name: p.read_text(encoding="utf-8") for p in sorted(d.iterdir())
                if p.is_file() and p.name != "bundle.json"}
        out[d.name] = {"objective": meta["objective"], "artifacts": arts}
    return out


def generated_bundles(seed: int, tmp: Path) -> dict[str, dict]:
    spec = importlib.util.spec_from_file_location("generate_bundles", ROOT / "samples" / "generate_bundles.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    out = tmp / f"seed{seed}"
    gen.generate(out, seed)
    return load_bundles(out)


def execute(api: Client, objective: str, artifacts: dict, planner: str) -> tuple[dict, float]:
    t0 = time.perf_counter()
    run = api.post("/api/v1/runs", {"objective": objective, "planner": planner, "artifacts": artifacts})
    submit_s = time.perf_counter() - t0
    return api.wait_run(run["id"]), submit_s


def detection(api: Client, seeds: list[int], tmp: Path, only: list[str] | None, agent_caps: dict) -> list[dict]:
    rows = []
    for seed in seeds:
        bundles = load_bundles(BUNDLES) if seed == 0 else generated_bundles(seed, tmp)
        for name, b in bundles.items():
            if only and name not in only:
                continue
            run, submit_s = execute(api, b["objective"], b["artifacts"], "rule")
            checks = [c.as_dict() for c in evaluate(name, run, b["artifacts"], agent_caps)]
            passed = sum(1 for c in checks if c["passed"])
            total = sum(1 for c in checks if c["kind"] == "computed")
            log(f"  detection seed={seed} {name}: run {run['state']}, {passed}/{total} checks")
            rows.append({"seed": seed, "bundle": name, "run_id": run["id"], "state": run["state"],
                         "submit_s": round(submit_s, 4), "timing": run_timing(run), "checks": checks})
    return rows


def planning(api: Client, bundles: dict[str, dict], planners: list[str], repeats: int, cap_agents: dict) -> list[dict]:
    rows = []
    for name, b in bundles.items():
        variants = {"original": b["objective"], **REWORDINGS[name]}
        for variant, objective in variants.items():
            for planner in planners:
                for rep in range(repeats if planner == "llm" else 1):
                    row = {"bundle": name, "variant": variant, "objective": objective, "planner": planner,
                           "repeat": rep}
                    t0 = time.perf_counter()
                    try:
                        res = api.post("/api/v1/plans", {"objective": objective, "planner": planner,
                                                         "artifacts": b["artifacts"]})
                        row.update(ok=True, latency_s=round(time.perf_counter() - t0, 3),
                                   planner_used=res["planner_used"], warnings=res["warnings"],
                                   llm_rounds=len(res["attempts"]),
                                   repaired=len(res["attempts"]) > 1,
                                   metrics=plan_metrics(res["plan"], TRUTH[name].capabilities, cap_agents))
                    except ApiError as exc:
                        err = exc.body.get("error", {}) if isinstance(exc.body, dict) else {}
                        row.update(ok=False, latency_s=round(time.perf_counter() - t0, 3), http=exc.status,
                                   error_code=err.get("code"), error=str(err.get("message", exc.body))[:300])
                    m = row.get("metrics") or {}
                    log(f"  plan {planner:4} {name}/{variant}: "
                        + (f"exact={m['exact']} recall={m['recall']} precision={m['precision']} "
                           f"{row['latency_s']}s" if row["ok"] else f"failed ({row.get('error_code')})"))
                    rows.append(row)
    return rows


def llm_e2e(api: Client, bundles: dict[str, dict], cap_agents: dict, agent_caps: dict) -> list[dict]:
    rows = []
    for name, b in bundles.items():
        try:
            run, submit_s = execute(api, b["objective"], b["artifacts"], "llm")
        except ApiError as exc:
            log(f"  llm e2e {name}: planning failed (HTTP {exc.status})")
            rows.append({"bundle": name, "planned": False, "error": str(exc)[:300]})
            continue
        checks = [c.as_dict() for c in evaluate(name, run, b["artifacts"], agent_caps)]
        passed = sum(1 for c in checks if c["passed"])
        total = sum(1 for c in checks if c["kind"] == "computed")
        log(f"  llm e2e {name}: run {run['state']}, {passed}/{total} checks")
        rows.append({"bundle": name, "planned": True, "run_id": run["id"], "state": run["state"],
                     "planner_used": run["planner"], "submit_s": round(submit_s, 3), "timing": run_timing(run),
                     "plan": plan_metrics({"tasks": [{"key": t["task_key"], "depends_on": t["depends_on"],
                                                      "required_capabilities": t["required_capabilities"]}
                                                     for t in run["tasks"]]}, TRUTH[name].capabilities, cap_agents),
                     "checks": checks})
    return rows


def faults(api: Client, bundles: dict[str, dict]) -> list[dict]:
    rows = []
    for case in FAULTS:
        if case.bundle not in bundles:
            continue
        b = bundles[case.bundle]
        arts = case.mutate(dict(b["artifacts"]))
        try:
            run, _ = execute(api, case.objective or b["objective"], arts, "rule")
            ok, observed = case.judge(run)
            row = {"id": case.id, "bundle": case.bundle, "fault": case.description, "expected": case.expectation,
                   "passed": ok, "observed": observed, "run_id": run["id"], "run_state": run["state"]}
        except ApiError as exc:
            code = exc.body.get("error", {}).get("code") if isinstance(exc.body, dict) else None
            ok = case.refusal_ok and 400 <= exc.status < 500 and code is not None
            row = {"id": case.id, "bundle": case.bundle, "fault": case.description, "expected": case.expectation,
                   "passed": ok, "observed": f"request refused: {exc}"[:300]}
        log(f"  fault {case.id}: {'as expected' if row['passed'] else 'NOT as expected'} - {row['observed'][:120]}")
        rows.append(row)
    return rows


def environment(api: Client) -> dict:
    def git(*args: str) -> str | None:
        try:
            return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return None
    settings = api.get("/api/v1/settings")
    try:
        llm = api.get("/api/v1/llm/health")
    except ApiError as exc:
        llm = {"error": str(exc)}
    return {"git_commit": git("rev-parse", "--short", "HEAD"), "git_dirty": bool(git("status", "--porcelain")),
            "client_python": platform.python_version(), "client_os": platform.platform(),
            "api_settings": settings, "llm_health": llm,
            "agents": sorted({a for c in api.get("/api/v1/capabilities") for a in c["agents"]})}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="EAOS evaluation harness")
    ap.add_argument("--base", default="http://localhost:8080")
    ap.add_argument("--api-key")
    ap.add_argument("--seeds", type=int, default=5, help="noise seeds for detection (0 = committed samples)")
    ap.add_argument("--planner-repeats", type=int, default=1, help="LLM planner samples per objective")
    ap.add_argument("--no-llm", action="store_true", help="skip the LLM planner phases")
    ap.add_argument("--skip", nargs="*", default=[], choices=["detection", "planning", "llm_e2e", "faults"])
    ap.add_argument("--bundles", nargs="*", help="only these bundles (default: all)")
    ap.add_argument("--out", type=Path, default=ROOT / "evaluation" / "results")
    a = ap.parse_args(argv)

    api = Client(a.base, load_key(a.api_key))
    started = datetime.now(timezone.utc)
    results: dict = {"started_at": started.isoformat(), "environment": environment(api),
                     "config": {"seeds": list(range(a.seeds)), "planner_repeats": a.planner_repeats,
                                "llm": not a.no_llm, "skipped": a.skip, "bundles": a.bundles or "all"}}
    usage0 = api.llm_totals()
    cap_agents, agent_caps = api.capability_map()
    base = {k: v for k, v in load_bundles(BUNDLES).items() if not a.bundles or k in a.bundles}
    with tempfile.TemporaryDirectory(prefix="eaos-eval-") as tmp:
        if "detection" not in a.skip:
            log("detection (rule planner)")
            results["detection"] = detection(api, list(range(a.seeds)), Path(tmp), a.bundles, agent_caps)
    if "planning" not in a.skip:
        log("planning")
        results["planning"] = planning(api, base, ["rule"] if a.no_llm else ["rule", "llm"], a.planner_repeats, cap_agents)
    if "llm_e2e" not in a.skip and not a.no_llm:
        log("end-to-end with the LLM planner")
        results["llm_e2e"] = llm_e2e(api, base, cap_agents, agent_caps)
    if "faults" not in a.skip:
        log("fault injection")
        results["faults"] = faults(api, base)
    usage1 = api.llm_totals()
    results["llm_usage"] = {k: usage1[k] - usage0[k] for k in usage0}
    finished = datetime.now(timezone.utc)
    results["finished_at"] = finished.isoformat()
    results["duration_s"] = round((finished - started).total_seconds(), 1)

    out = a.out / started.strftime("%Y%m%dT%H%M%SZ")
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(results, indent=1, default=str) + "\n", encoding="utf-8")
    (out / "report.md").write_text(render(results), encoding="utf-8")
    log(f"\nwrote {out / 'report.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
