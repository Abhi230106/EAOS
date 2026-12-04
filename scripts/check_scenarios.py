"""Run every ready-made scenario (D-36) against a running stack: plan it, run it, report the outcome.

Also sends a few typed requests to /scenarios/interpret and reports what the model matched. Nothing here is a
benchmark: it is a live check that every catalogue entry plans and runs. The API key is read as the smoke test does.

    python scripts/check_scenarios.py [--base http://127.0.0.1:8080] [--only s01,s08] [--no-ai]
"""
from __future__ import annotations

import argparse
import sys
import time
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smoke_test as st  # noqa: E402  (reuse its key loading and HTTP helper)

TYPED = [  # (request, scenario ids that would be a correct match)
    ("who still has admin rights but no two-factor login?", {"s34", "s32", "s33"}),
    ("why did payments go down last month and what change broke it?", {"s01", "s02", "s08", "s05", "s06"}),
    ("are we ok to ship the new payments version?", {"s09", "s10", "s17", "s18", "s19", "s20"}),
    ("our AWS bill went up, what is costing us money?", {"s26", "s27", "s28", "s29", "s31"}),
    ("book me a flight to Goa", {None}),
]


def run_scenario(base: str, sid: str) -> tuple[bool, str]:
    _, sc = st.http(base, "GET", f"/api/v1/scenarios/{sid}")
    body = {"objective": sc["objective"], "dataset_csv": sc["dataset_csv"], "planner": sc["planner"],
            "artifacts": sc["artifacts"]}
    _, plan = st.http(base, "POST", "/api/v1/plans", body, timeout=240)
    used = plan["planner_used"] + (" (fallback)" if plan.get("fallback_reason") else "")
    _, run = st.http(base, "POST", "/api/v1/runs", {"plan": plan["plan"], "dataset_csv": sc["dataset_csv"],
                                                     "artifacts": sc["artifacts"]})
    for _ in range(600):
        _, r = st.http(base, "GET", f"/api/v1/runs/{run['id']}")
        if not r["active"]:
            break
        time.sleep(0.5)
    tasks = len(plan["plan"]["tasks"])
    ok = r["state"] == "SUCCEEDED"
    return ok, f"{sc['title']}: planner {used}, {tasks} tasks, run {r['state']}, warnings {len(plan['warnings'])}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8080")
    ap.add_argument("--api-key")
    ap.add_argument("--only")
    ap.add_argument("--no-ai", action="store_true")
    a = ap.parse_args()
    st.API_KEY = st.load_key(a.api_key)
    _, listed = st.http(a.base, "GET", "/api/v1/scenarios")
    ids = [s["id"] for s in listed if not a.only or s["id"] in a.only.split(",")]
    if a.no_ai:
        ids = [i for i in ids if next(s for s in listed if s["id"] == i)["planner"] == "rule"]
    print(f"scenarios: {len(ids)} of {len(listed)}")
    for sid in ids:
        try:
            ok, detail = run_scenario(a.base, sid)
        except urllib.error.HTTPError as exc:
            ok, detail = False, f"HTTP {exc.code}: {exc.read()[:200]!r}"
        st.check(sid, ok, detail)
    if not a.no_ai and not a.only:
        print("typed requests (model-generated matches)")
        for text, good in TYPED:
            try:
                _, r = st.http(a.base, "POST", "/api/v1/scenarios/interpret", {"request": text}, timeout=120)
                st.check(f"interpret: {text}", r["scenario_id"] in good,
                         f"-> {r['scenario_id']} {r['scenario_title'] or ''} | {r['objective']}")
            except urllib.error.HTTPError as exc:
                st.check(f"interpret: {text}", False, f"HTTP {exc.code}")
    passed = sum(1 for _, ok, _ in st.RESULTS if ok)
    print(f"\n{passed}/{len(st.RESULTS)} passed")
    return 0 if passed == len(st.RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
