"""Demo helper for the live presentation (standard library only).

    python scripts/demo.py check      # is everything ready? also warms up the local model (first call is slow)
    python scripts/demo.py routing    # routing that learns: degrade one instance, run 15 access reviews, show the shift
    python scripts/demo.py clear      # remove every simulated fault

The API key is read like the smoke test does (--api-key, $EAOS_API_KEY, or the first key in ./.env); it is never
printed. Everything shown is measured from the live stack.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evaluation.client import ApiError, Client, load_key  # noqa: E402

A, B = "agent-access-reviewer", "agent-access-reviewer-2"


def ok(msg: str) -> None:
    print(f"  [ OK ] {msg}", flush=True)


def bad(msg: str) -> None:
    print(f"  [FAIL] {msg}", flush=True)


def check(api: Client) -> int:
    failures = 0
    try:
        ready = api.call("GET", "/health/ready", timeout=10)
        ok(f"API ready (database {ready.get('status', 'ok')})")
    except Exception as exc:  # noqa: BLE001
        bad(f"API not reachable at {api.base}: {exc}. Is Docker Desktop running? Then: docker compose up -d")
        return 1
    try:
        me = api.get("/api/v1/auth/whoami")
        ok(f"API key accepted (signed in as {me['principal']})")
    except ApiError as exc:
        bad(f"API key rejected (HTTP {exc.status}); check EAOS_API_KEYS in .env")
        return 1
    agents = api.get("/api/v1/agents")
    ok(f"{len(agents)} agents registered")
    faults = api.get("/api/v1/faults")
    if faults:
        bad(f"simulated faults still active on {sorted(faults)}; run: python scripts/demo.py clear")
        failures += 1
    else:
        ok("no simulated faults active")
    llm = api.get("/api/v1/llm/health")
    oll = llm["providers"]["ollama"]
    if oll.get("ok") and oll.get("default_model_available"):
        ok(f"Ollama reachable, model {oll.get('default_model')} available")
        print("  ...  warming up the model with one LLM plan (first call can take 30-70 s)", flush=True)
        bundle = api.get("/api/v1/sample-bundles/design_doc_summary")
        t0 = time.perf_counter()
        try:
            plan = api.post("/api/v1/plans", {"objective": bundle["objective"], "planner": "auto",
                                              "artifacts": bundle["artifacts"]}, timeout=300)
            ok(f"model warm: plan by '{plan['planner_used']}' planner in {time.perf_counter() - t0:.1f} s")
        except ApiError as exc:
            bad(f"warm-up plan failed: HTTP {exc.status}")
            failures += 1
    else:
        bad("Ollama not reachable or qwen2.5:7b missing: start Ollama (LLM parts of the demo need it)")
        failures += 1
    print("\nReady for the demo." if not failures else f"\n{failures} problem(s) above.")
    return 1 if failures else 0


def routing(api: Client, runs: int, rate: float) -> int:
    bundle = api.get("/api/v1/sample-bundles/access_review")
    before = {k: api.get(f"/api/v1/agents/{k}/metrics") for k in (A, B)}
    print(f"Instance A = {A}: reliability {before[A]['reliability']:.2f} over {before[A]['samples']} attempts")
    print(f"Instance B = {B}: reliability {before[B]['reliability']:.2f} over {before[B]['samples']} attempts")
    print(f"\nInjecting a simulated fault: A now fails {rate:.0%} of its attempts.\n")
    api.call("PUT", f"/api/v1/agents/{A}/fault", {"failure_rate": rate, "latency_ms": 0})
    try:
        line = []
        for i in range(runs):
            run = api.post("/api/v1/runs", {"objective": bundle["objective"], "planner": "rule",
                                            "artifacts": bundle["artifacts"]})
            run = api.wait_run(run["id"])
            decisions = api.get(f"/api/v1/runs/{run['id']}/selections")
            first = decisions[0]["ranked"][0]["agent_key"] if decisions else None
            mark = ("A" if first == A else "B") + ("->B" if len(decisions) > 1 and first == A else "")
            line.append(mark + ("" if run["state"] == "SUCCEEDED" else "!"))
            print(f"  run {i + 1:2d}: first choice {'A (faulty)' if first == A else 'B (healthy)'}"
                  f"{'  - failed, retried on B (failover)' if len(decisions) > 1 else ''}  -> {run['state']}",
                  flush=True)
    finally:
        api.call("DELETE", f"/api/v1/agents/{A}/fault")
        print("\nFault cleared.")
    after = {k: api.get(f"/api/v1/agents/{k}/metrics") for k in (A, B)}
    print("\nSequence:", " ".join(line), "  (A->B = failover; ! = run failed)")
    for k, label in ((A, "A"), (B, "B")):
        print(f"{label}: reliability {before[k]['reliability']:.2f} -> {after[k]['reliability']:.2f} "
              f"({after[k]['successes']} ok, {after[k]['failures']} failed in the last {after[k]['samples']} attempts)")
    print("\nOpen Routing Inspector or Agents in the dashboard to show the same numbers.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=["check", "routing", "clear"])
    ap.add_argument("--base", default="http://localhost:8080")
    ap.add_argument("--api-key")
    ap.add_argument("--runs", type=int, default=15)
    ap.add_argument("--rate", type=float, default=0.7, help="failure rate injected into instance A")
    a = ap.parse_args()
    api = Client(a.base, load_key(a.api_key))
    if a.action == "check":
        return check(api)
    if a.action == "routing":
        return routing(api, a.runs, a.rate)
    for key in api.get("/api/v1/faults"):
        api.call("DELETE", f"/api/v1/agents/{key}/fault")
        print(f"cleared {key}")
    print("no simulated faults active")
    return 0


if __name__ == "__main__":
    sys.exit(main())
