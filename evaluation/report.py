"""Render results.json as Markdown. Every number here is computed from the results of one invocation."""
from __future__ import annotations

from collections import defaultdict
from statistics import mean, median


def _pct(n: float, d: float) -> str:
    return f"{100 * n / d:.0f}% ({n:g}/{d:g})" if d else "n/a"


def _f(x: float | None, nd: int = 2) -> str:
    return "n/a" if x is None else f"{x:.{nd}f}"


def _table(head: list[str], rows: list[list]) -> list[str]:
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(str(c).replace("|", "\\|").replace("\n", " ") for c in r) + " |" for r in rows]
    return out + [""]


def exact(m: dict) -> bool:
    """Exact plan: right agents, none twice, all routable, and the aggregator (if any) after every other task.
    Recomputed here so results.json files written before the wiring rule was enforced render consistently."""
    return bool(m["exact"]) and m.get("aggregator_wired") is not False


def _prf(checks: list[dict]) -> tuple[int, int, int]:
    tp = sum(c["tp"] or 0 for c in checks if c.get("tp") is not None)
    fp = sum(c["fp"] or 0 for c in checks if c.get("fp") is not None)
    fn = sum(c["fn"] or 0 for c in checks if c.get("fn") is not None)
    return tp, fp, fn


def detection_section(rows: list[dict]) -> list[str]:
    out = ["## 1. Detection of planted problems (computed agents, rule planner)", ""]
    seeds = sorted({r["seed"] for r in rows})
    out.append(f"Each bundle was run once per noise seed ({len(seeds)} seeds: {seeds}; seed 0 = the committed "
               "samples, others generated fresh for this evaluation). A check passes when the agent output matches "
               "the planted fact (`evaluation/truth.py`).")
    out.append("")
    computed = [c for r in rows for c in r["checks"] if c["kind"] == "computed"]
    passed = sum(1 for c in computed if c["passed"])
    tp, fp, fn = _prf(computed)
    p = tp / (tp + fp) if tp + fp else None
    rc = tp / (tp + fn) if tp + fn else None
    out.append(f"**Overall: {_pct(passed, len(computed))} of computed checks passed.** "
               f"Entity-level (items that should or should not be flagged, micro-averaged): "
               f"precision {_f(p, 3)}, recall {_f(rc, 3)} (TP {tp}, FP {fp}, FN {fn}).")
    out.append("")
    per_bundle = defaultdict(list)
    for r in rows:
        per_bundle[r["bundle"]].append(r)
    tbl = []
    for b, rs in sorted(per_bundle.items()):
        cs = [c for r in rs for c in r["checks"] if c["kind"] == "computed"]
        if not cs:
            continue
        btp, bfp, bfn = _prf(cs)
        tbl.append([b, len({c["id"] for c in cs}), _pct(sum(1 for c in cs if c["passed"]), len(cs)),
                    _f(btp / (btp + bfp), 3) if btp + bfp else "n/a", _f(btp / (btp + bfn), 3) if btp + bfn else "n/a",
                    sum(1 for r in rs if r["state"] != "SUCCEEDED")])
    out += _table(["bundle", "checks", "passed (all seeds)", "entity precision", "entity recall", "runs not SUCCEEDED"],
                  tbl)
    per_check: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        for c in r["checks"]:
            if c["kind"] == "computed":
                per_check[(r["bundle"], c["id"])].append({**c, "seed": r["seed"]})
    tbl = [[b, cid, cs[0]["description"], f"{sum(1 for c in cs if c['passed'])}/{len(cs)}"]
           for (b, cid), cs in sorted(per_check.items())]
    out += ["<details><summary>Per-check results</summary>", ""]
    out += _table(["bundle", "check", "planted fact", "passed / seeds"], tbl)
    out += ["</details>", ""]
    fails = [(r["bundle"], r["seed"], c) for r in rows for c in r["checks"] if c["kind"] == "computed" and not c["passed"]]
    if fails:
        out += ["**Failed checks** (observed output):", ""]
        out += _table(["bundle", "seed", "check", "observed"], [[b, s, c["id"], c["observed"]] for b, s, c in fails])
    else:
        out += ["No computed check failed.", ""]
    return out


def model_section(rows: list[dict], e2e: list[dict]) -> list[str]:
    ms = defaultdict(list)
    for r in rows + [r for r in e2e if r.get("planned")]:
        for c in r["checks"]:
            if c["kind"] == "model":
                ms[c["id"]].append(c)
    if not ms:
        return []
    out = ["## 2. Model-generated output (measured, not pass/fail)", "",
           "These measure text written by the local model. Each run of a bundle is one sample.", ""]
    tbl = []
    for mid, cs in sorted(ms.items()):
        vals = [c["value"] for c in cs if c["value"] is not None]
        tbl.append([mid, cs[0]["description"], len(vals), _f(mean(vals)) if vals else "n/a",
                    _f(min(vals)) if vals else "n/a", _f(max(vals)) if vals else "n/a",
                    len(cs) - len(vals)])
    out += _table(["measure", "what", "samples", "mean", "min", "max", "not measured"], tbl)
    examples = {mid: cs[0]["observed"] for mid, cs in ms.items()}
    out += ["Example observations: " + "; ".join(f"`{k}`: {v}" for k, v in sorted(examples.items())), ""]
    return out


def planning_section(rows: list[dict]) -> list[str]:
    if not rows:
        return []
    out = ["## 3. Planning accuracy", "",
           "Each bundle's objective plus three hand-written rewordings (`evaluation/cases.py`): rephrased, terse, and "
           "vague (\"have a look at these files\"). Agents declare several capability names, so plans are compared "
           "by the agents they route to: a plan is an exact match when that agent set equals the expected one, with no "
           "agent used twice and no task that no agent can run; for release and incident workflows the aggregator must also depend on "
           "every other task. LLM-planner failures are plans the planner could not produce or repair (the `auto` mode "
           "used by the dashboard then falls back to the rule planner).", ""]
    tbl = []
    for planner in sorted({r["planner"] for r in rows}):
        rs = [r for r in rows if r["planner"] == planner]
        ok = [r for r in rs if r["ok"]]
        wired = [r["metrics"]["aggregator_wired"] for r in ok if r["metrics"]["aggregator_wired"] is not None]
        tbl.append([planner, len(rs), _pct(len(ok), len(rs)),
                    _pct(sum(1 for r in ok if exact(r["metrics"])), len(rs)),
                    _f(mean(r["metrics"]["recall"] for r in ok)) if ok else "n/a",
                    _f(mean(r["metrics"]["precision"] for r in ok)) if ok else "n/a",
                    _pct(sum(wired), len(wired)) if wired else "n/a",
                    _pct(sum(1 for r in ok if r.get("repaired")), len(ok)) if planner == "llm" and ok else "-",
                    _f(median(r["latency_s"] for r in ok)) if ok else "n/a"])
    out += _table(["planner", "plans", "produced", "exact match", "mean recall", "mean precision",
                   "aggregator wired", "needed repair", "median latency (s)"], tbl)
    variants = ["original", "rephrased", "terse", "vague"]
    tbl = []
    for planner in sorted({r["planner"] for r in rows}):
        line = [planner]
        for v in variants:
            rs = [r for r in rows if r["planner"] == planner and r["variant"] == v]
            line.append(_pct(sum(1 for r in rs if r["ok"] and exact(r["metrics"])), len(rs)))
        tbl.append(line)
    out += ["Exact match by objective wording:", ""] + _table(["planner"] + variants, tbl)
    misses = [r for r in rows if not r["ok"] or not exact(r["metrics"])]
    if misses:
        out += ["<details><summary>Plans that were not an exact match</summary>", ""]
        out += _table(["planner", "bundle", "wording", "result"],
                      [[r["planner"], r["bundle"], r["variant"],
                        (f"agents {r['metrics']['agents']}; unroutable {r['metrics']['unroutable_tasks']}; "
                         f"agent used twice {r['metrics']['duplicates']}; recall {r['metrics']['recall']}, "
                         f"precision {r['metrics']['precision']}, aggregator wired {r['metrics']['aggregator_wired']}")
                        if r["ok"] else f"failed: {r.get('error_code')}: {r.get('error')}"] for r in misses])
        out += ["</details>", ""]
    return out


def e2e_section(rows: list[dict]) -> list[str]:
    if not rows:
        return []
    out = ["## 4. End to end with the LLM planner", "",
           "Each bundle's own objective planned by the LLM (strict mode, no fallback) and executed; the same "
           "computed checks as section 1.", ""]
    tbl = []
    for r in rows:
        if not r.get("planned"):
            tbl.append([r["bundle"], "planning failed", "-", "-", "-"])
            continue
        cs = [c for c in r["checks"] if c["kind"] == "computed"]
        tbl.append([r["bundle"], r["state"], exact(r["plan"]),
                    f"{sum(1 for c in cs if c['passed'])}/{len(cs)}" if cs else "model only",
                    _f(r["timing"].get("wall_s"))])
    return out + _table(["bundle", "run", "plan exact", "checks passed", "run wall time (s)"], tbl)


def fault_section(rows: list[dict]) -> list[str]:
    if not rows:
        return []
    out = ["## 5. Fault injection", "",
           f"**{_pct(sum(1 for r in rows if r['passed']), len(rows))} of fault cases behaved as expected.**", ""]
    return out + _table(["case", "fault", "expected behaviour", "as expected", "observed"],
                        [[r["id"], r["fault"], r["expected"], "yes" if r["passed"] else "**no**", r["observed"]]
                         for r in rows])


def performance_section(results: dict) -> list[str]:
    rows = results.get("detection") or []
    out = ["## 6. Run timings", "",
           "From the runs' own timestamps (section 1 runs). Wall = run start to finish; task sum = the sum of task "
           "durations; concurrency = task sum / wall (above 1 means tasks overlapped). Submit = HTTP time to plan "
           "and persist the run.", ""]
    per = defaultdict(list)
    for r in rows:
        if r["timing"]:
            per[r["bundle"]].append(r)
    tbl = [[b, len(rs), rs[0]["timing"]["tasks"], _f(median(r["timing"]["wall_s"] for r in rs), 3),
            _f(median(r["timing"]["task_sum_s"] for r in rs), 3),
            _f(median(r["timing"]["concurrency"] or 0 for r in rs)), _f(median(r["submit_s"] for r in rs), 3)]
           for b, rs in sorted(per.items())]
    out += _table(["bundle", "runs", "tasks", "median wall (s)", "median task sum (s)", "median concurrency",
                   "median submit (s)"], tbl)
    u = results.get("llm_usage") or {}
    if u:
        out += [f"Model calls during this evaluation: {u.get('calls', 0):g} ({u.get('failed', 0):g} failed), "
                f"{u.get('tokens_in', 0):g} tokens in, {u.get('tokens_out', 0):g} tokens out (from `llm_usage`).", ""]
    return out


def render(results: dict) -> str:
    env = results["environment"]
    s = env.get("api_settings") or {}
    llm = s.get("llm") or {}
    model = (llm.get("ollama") or {}).get("model") or "see results.json"
    cloud = llm.get("cloud") or {}
    if cloud.get("configured"):
        model += f" (cloud provider also configured: `{cloud.get('model')}`)"
    head = ["# EAOS evaluation report", "",
            f"* Run: {results['started_at']} to {results['finished_at']} ({results['duration_s']} s)",
            f"* Code: commit `{env.get('git_commit')}`" + (" with uncommitted changes" if env.get("git_dirty") else ""),
            f"* Local model: `{model}`",
            f"* Seeds: {results['config']['seeds']}; LLM planner samples per objective: "
            f"{results['config']['planner_repeats']}; LLM phases: {'on' if results['config']['llm'] else 'off'}",
            "* Data: synthetic bundles from `samples/generate_bundles.py` with planted problems. "
            "Generated by `python -m evaluation.run`; every number below was measured in this run.", ""]
    body = (detection_section(results.get("detection") or [])
            + model_section(results.get("detection") or [], results.get("llm_e2e") or [])
            + planning_section(results.get("planning") or [])
            + e2e_section(results.get("llm_e2e") or [])
            + fault_section(results.get("faults") or [])
            + performance_section(results))
    tail = ["## Limits of this evaluation", "",
            "* The data is synthetic and the ground truth was written by the same project that built the agents; "
            "passing shows the agents find what they were designed to find, not that they generalise to real "
            "systems.",
            "* Other seeds change the background noise, not the planted problems or file formats.",
            "* Planner rewordings are hand-written, and LLM results are a small sample from one local model on one "
            "machine; timings depend on that machine.", ""]
    return "\n".join(head + body + tail)


if __name__ == "__main__":  # re-render a report from its results.json: python -m evaluation.report <results.json>
    import json
    import sys
    from pathlib import Path

    src = Path(sys.argv[1])
    (src.parent / "report.md").write_text(render(json.loads(src.read_text(encoding="utf-8"))), encoding="utf-8")
    print(f"wrote {src.parent / 'report.md'}")
