"""Routing study (D-32): does selection learn which agent instance to use, and how fast?

    python -m evaluation.routing_study                 # default: 10 repetitions per condition (~5-10 min)
    python -m evaluation.routing_study --reps 3        # quick

In-process, against the real runtime, selector, metrics and PostgreSQL (the *test* database, emptied before every
repetition so each one starts with no history). Two instances of the real Access Reviewer agent run a real access
review on the committed sample (``samples/bundles/access_review``). One instance is degraded with fault injection,
which labels every injected failure as simulated. Each condition runs a sequence of single-task runs one after
another and records which instance selection chose first, whether that attempt succeeded, how many attempts the
task needed (failover moves a retry to the other instance) and whether the run succeeded.

Conditions (instance A = ``agent-access-reviewer``, B = ``agent-access-reviewer-2``):
* ``a_unreliable``  A fails 50% of attempts from the start.
* ``a_breaks_later`` both healthy for the first 20 runs, then A fails 80% of attempts.
* ``a_slow``        A is healthy but 150 ms slower on every attempt.
Each under ``greedy`` (posterior mean, no exploration) and ``thompson`` (posterior sample).

Backoff sleeps between retries are skipped (they only add waiting time); everything else is the production path.
Results: evaluation/results/routing-<UTC timestamp>/results.json and report.md.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import select, text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.agents.operations import AccessReviewerAgent  # noqa: E402
from app.contracts.plan import PlanSpec  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.models import AgentRow, TaskAttemptRow  # noqa: E402
from app.db.repositories import RunRepository  # noqa: E402
from app.registry.catalog import AgentCatalog  # noqa: E402
from app.runtime.faults import FaultInjector  # noqa: E402
from app.runtime.run_manager import RunManager  # noqa: E402
from app.tools.fabric import tool_fabric  # noqa: E402

A, B = "agent-access-reviewer", "agent-access-reviewer-2"
TOOLS = tool_fabric.available_tools()
IAM = (ROOT / "samples" / "bundles" / "access_review" / "iam_users.csv").read_text(encoding="utf-8")


@dataclass(frozen=True)
class Condition:
    name: str
    description: str
    runs: int
    phases: tuple[tuple[int, float, float], ...]  # (from run index, A failure rate, A added latency ms)


CONDITIONS = [
    Condition("a_unreliable", "A fails 50% of attempts from the start", 40, ((0, 0.5, 0.0),)),
    Condition("a_breaks_later", "both healthy for 20 runs, then A fails 80% of attempts", 50,
              ((0, 0.0, 0.0), (20, 0.8, 0.0))),
    Condition("a_slow", "A healthy but 150 ms slower per attempt", 40, ((0, 0.0, 150.0),)),
]


def plan() -> PlanSpec:
    return PlanSpec(objective="routing study: access review", planner="manual", tasks=[
        {"key": "review", "title": "Access review", "required_capabilities": ["access_review"],
         "inputs": {"source": "iam_users.csv"}}])


async def no_sleep(_s: float) -> None:
    return None


async def reset(engine) -> None:
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


async def one_sequence(engine, cond: Condition, strategy: str, seed: int) -> list[dict]:
    await reset(engine)
    sm = async_sessionmaker(engine, expire_on_commit=False)
    catalog = AgentCatalog(TOOLS)
    a, b = AccessReviewerAgent(), AccessReviewerAgent()
    b.id, b.name = B, f"{b.name} (instance 2)"
    catalog.add(a)
    catalog.add(b)
    async with sm() as s:
        await catalog.sync_to_db(s)
        await s.commit()
        keys = {r.id: r.agent_key for r in (await s.execute(select(AgentRow))).scalars()}
    faults = FaultInjector(random.Random(1000 + seed))
    mgr = RunManager(catalog, sessionmaker=lambda: sm, sleep=no_sleep, rng=random.Random(seed),
                     faults=faults, selection_rng=random.Random(seed))
    rows = []
    try:
        for i in range(cond.runs):
            for start, rate, latency in cond.phases:
                if i == start:
                    faults.set(A, failure_rate=rate, latency_ms=latency, set_by="routing_study")
            run = await mgr.submit(plan(), artifacts={"iam_users.csv": IAM}, selection_strategy=strategy)
            await mgr.wait(run.id, 60)
            async with sm() as s:
                repo = RunRepository(s)
                r = await repo.require_run(run.id)
                decisions = await repo.selections_for_run(run.id)
                attempts = (await s.execute(select(TaskAttemptRow).where(TaskAttemptRow.run_id == run.id)
                                            .order_by(TaskAttemptRow.attempt_no))).scalars().all()
            first = keys.get(decisions[0].chosen_agent_id) if decisions else None
            rows.append({"run": i, "first_choice": first, "first_attempt_ok": bool(attempts) and
                         attempts[0].state.value == "SUCCEEDED", "attempts": len(attempts),
                         "failovers": max(0, len(decisions) - 1),
                         "injected_failures": sum(1 for x in attempts if (x.error or {}).get("injected")),
                         "run_state": r.state.value,
                         "first_attempt_ms": attempts[0].duration_ms if attempts else None})
    finally:
        await mgr.shutdown()
    return rows


def summarise(rows_by_rep: list[list[dict]], cond: Condition, block: int = 10) -> dict:
    """Per block of runs: share of first choices on B (the instance that is never degraded), mean over reps."""
    n = cond.runs
    blocks = []
    for lo in range(0, n, block):
        shares = [sum(1 for r in rows[lo:lo + block] if r["first_choice"] == B) / len(rows[lo:lo + block])
                  for rows in rows_by_rep]
        blocks.append({"runs": f"{lo + 1}-{min(lo + block, n)}", "share_B_mean": round(statistics.mean(shares), 3),
                       "share_B_min": round(min(shares), 3), "share_B_max": round(max(shares), 3)})
    flat = [r for rows in rows_by_rep for r in rows]
    degraded_from = cond.phases[-1][0] if cond.name == "a_breaks_later" else 0
    after = [r for rows in rows_by_rep for r in rows[degraded_from:]]
    return {
        "blocks": blocks,
        "first_attempt_success": round(sum(r["first_attempt_ok"] for r in after) / len(after), 3),
        "run_success": round(sum(r["run_state"] == "SUCCEEDED" for r in flat) / len(flat), 3),
        "mean_attempts": round(statistics.mean(r["attempts"] for r in after), 3),
        "failover_share": round(sum(r["failovers"] > 0 for r in after) / len(after), 3),
        "first_choices_on_A_while_degraded": round(statistics.mean(
            sum(1 for r in rows[degraded_from:] if r["first_choice"] == A) for rows in rows_by_rep), 2),
        "injected_failures": sum(r["injected_failures"] for r in flat),
        "first_attempt_ms_median": round(statistics.median(r["first_attempt_ms"] for r in flat
                                                           if r["first_attempt_ms"] is not None), 1),
    }


def render(results: dict) -> str:
    out = ["# Routing study report", "",
           f"* Run: {results['started_at']} ({results['duration_s']} s), commit `{results['git_commit']}`",
           f"* {results['reps']} repetitions per condition and strategy; each repetition starts with an empty database "
           "(no history). Seeds 0..reps-1 for selection and fault draws.",
           f"* Instances: A = `{A}` (degraded by fault injection), B = `{B}` (never degraded). Same implementation, "
           "real access review of the committed sample. Generated by `python -m evaluation.routing_study`.", ""]
    for cond in CONDITIONS:
        c = results["conditions"][cond.name]
        out += [f"## {cond.name}: {cond.description}", "",
                "Share of first choices on the healthy instance B, by block of runs (mean over repetitions, "
                "min-max in brackets):", ""]
        head = ["strategy"] + [b["runs"] for b in c["greedy"]["blocks"]]
        out += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        for strat in ("greedy", "thompson"):
            out.append("| " + " | ".join([strat] + [f"{b['share_B_mean']:.2f} ({b['share_B_min']:.1f}-{b['share_B_max']:.1f})"
                                                     for b in c[strat]["blocks"]]) + " |")
        out += ["", "| strategy | first choices on A while degraded (per sequence) | first-attempt success | "
                "tasks needing failover | mean attempts | run success | median first-attempt ms |",
                "|---|---|---|---|---|---|---|"]
        for strat in ("greedy", "thompson"):
            s = c[strat]
            out.append(f"| {strat} | {s['first_choices_on_A_while_degraded']} | {s['first_attempt_success']:.2f} | "
                       f"{s['failover_share']:.2f} | {s['mean_attempts']:.2f} | {s['run_success']:.2f} | "
                       f"{s['first_attempt_ms_median']} |")
        out.append("")
    out += ["## Notes", "",
            "* Degradation is simulated by fault injection; every injected failure is labelled in the attempt record. "
            f"Injected failures in this study: {results['injected_failures_total']}.",
            "* 'While degraded' counts from run 21 in `a_breaks_later` and from run 1 otherwise; run success covers "
            "all runs.",
            "* Both instances run the same code, so the study measures routing, not agent quality.", ""]
    return "\n".join(out)


async def main_async(reps: int, out_dir: Path) -> Path:
    started = datetime.now(timezone.utc)
    url = settings.TEST_DATABASE_URL
    cfg = Config(str(ROOT / "backend" / "alembic.ini"))
    cfg.attributes["db_url"], cfg.attributes["skip_logging_config"] = url, True
    await asyncio.to_thread(command.upgrade, cfg, "head")
    engine = create_async_engine(url)
    results: dict = {"started_at": started.isoformat(), "reps": reps, "conditions": {}, "raw": {}}
    try:
        for cond in CONDITIONS:
            results["conditions"][cond.name] = {}
            for strategy in ("greedy", "thompson"):
                reps_rows = []
                for seed in range(reps):
                    reps_rows.append(await one_sequence(engine, cond, strategy, seed))
                    print(f"  {cond.name} {strategy} seed {seed}: "
                          f"B chosen first {sum(r['first_choice'] == B for r in reps_rows[-1])}/{cond.runs}",
                          flush=True)
                results["conditions"][cond.name][strategy] = summarise(reps_rows, cond)
                results["raw"][f"{cond.name}/{strategy}"] = reps_rows
        await reset(engine)
    finally:
        await engine.dispose()
    import subprocess
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                             check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        sha = None
    results["git_commit"] = sha
    results["duration_s"] = round((datetime.now(timezone.utc) - started).total_seconds(), 1)
    results["injected_failures_total"] = sum(s["injected_failures"] for c in results["conditions"].values()
                                             for s in c.values())
    out = out_dir / f"routing-{started.strftime('%Y%m%dT%H%M%SZ')}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8")
    (out / "report.md").write_text(render(results), encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="EAOS routing study (D-32)")
    ap.add_argument("--reps", type=int, default=10)
    ap.add_argument("--out", type=Path, default=ROOT / "evaluation" / "results")
    a = ap.parse_args(argv)
    if settings.TEST_DATABASE_URL == settings.DATABASE_URL:
        raise SystemExit("TEST_DATABASE_URL must differ from DATABASE_URL (the study empties it)")
    out = asyncio.run(main_async(a.reps, a.out))
    print(f"wrote {out / 'report.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
