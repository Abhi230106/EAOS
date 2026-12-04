# Evaluation

How EAOS is evaluated, and where the measured results are. The harness lives in [`evaluation/`](../evaluation);
each invocation writes `results.json` and a generated `report.md` to `evaluation/results/<UTC timestamp>/`.
No number in this document or in a report is typed by hand: they are computed by `python -m evaluation.run`
from runs it starts on a live stack.

## Running it

```bash
docker compose up -d --build            # or the dev servers; Ollama on the host for the LLM phases
python -m evaluation.run                # full: 5 noise seeds, rule + LLM planner, faults (~1 hour on a laptop GPU)
python -m evaluation.run --seeds 2 --no-llm   # quick: computed checks and rule planner only (~1 minute)
python -m pytest evaluation -q          # offline tests of the harness itself
```

The API key is read like the smoke test does (`--api-key`, `$EAOS_API_KEY`, or the first key in `./.env`).

## What is measured

| Phase | Question | Method |
|---|---|---|
| 1. Detection | Do the agents find the planted problems, and only those? | Every bundle runs through the rule planner on the committed samples (seed 0) and on bundles freshly generated with other noise seeds. `evaluation/truth.py` restates each planted fact in `bundle.json` as a check on the agents' output (34 computed checks, 18 of them on which items are flagged). Checks about *which* items are flagged (users, packages, secrets, services, dates) also count true positives, false positives and misses, giving precision and recall. |
| 2. Model output | How good is the model-written text? | Measured, never pass/fail, and reported apart from computed checks (provenance rule): summary fact coverage (7 key facts of the design doc), numbers in the summary that do not appear in the document, share of quotes found verbatim, and numbers in the postmortem narrative that are absent from the computed evidence. |
| 3. Planning | Does the planner pick the right agents for differently worded requests? | Each bundle's objective plus three hand-written rewordings (rephrased, terse, vague), planned by the rule planner and by the LLM planner (strict mode, sampled twice). A plan is an *exact match* when its capability set equals the expected set without duplicates, and, for the release and incident workflows, the aggregating task depends (transitively) on every other task. |
| 4. LLM end to end | Do LLM-written plans also produce correct results? | Each bundle's objective planned by the LLM and executed; the phase-1 checks applied. |
| 5. Fault injection | Does the system fail visibly instead of inventing results? | A removed or corrupted artifact per case (`evaluation/cases.py`), each with the behaviour written down before running: the failing task fails, the run is not reported as a success, aggregators say what they could not evaluate. |
| 6. Timings | How long do runs take, and do tasks overlap? | From the runs' own timestamps: wall time, summed task time, their ratio, and submit latency; model calls and tokens from `llm_usage`. |

### Design choices

* **Black-box over HTTP.** The harness talks to the API exactly as the dashboard does (standard library only), so it
  measures the deployed system: authentication, planning, routing, runtime and persistence together.
* **Tolerances come from the generator, not from outputs.** For example, `samples/generate_bundles.py` deploys
  0.7 + 1.4 + 0.35 times a day, so the frequency check accepts 2.1–2.8 a day; disk usage grows 0.55 points a day
  from 52 %, so 85 % is about 11 days after the last sample and the check accepts 7–15. Checks never use the exact
  number an agent printed on one sample.
* **Unseen noise.** `generate_bundles.py --seed N` keeps the planted problems but draws different background data.
  Seed 0 reproduces the committed bundles byte for byte (tested). This guards against detectors tuned to one file.
* **A missing or failed task fails its checks.** It is never skipped, so a planner or runtime fault lowers the score.

## Limits

* Synthetic data with ground truth written by the same project that built the agents. Passing shows the agents find
  what they were designed to find on data shaped like the samples; it does not show they generalise to real systems.
* Other seeds vary the noise, not the planted problems or the file formats.
* The rewordings are hand-written, the LLM sample is small (two plans per objective, one local 7B model) and timings
  depend on the machine.
* Routing is measured by a separate in-process study (below), with identical instances degraded by fault
  injection; it does not compare genuinely different agent implementations.

## Results

Eight full runs are committed under `evaluation/results/`, each against the API image built from the code named. Each
run: 5 noise seeds, 2 LLM samples per objective, local `qwen2.5:7b`, about 10 minutes on the development laptop. The
table is produced by a script from the committed `results.json` files; each run's `report.md` has the detail.

| Run | Results | Code | Detection checks | Rule planner exact | LLM plans produced | LLM exact | LLM aggregator wired | LLM end to end succeeded | Fault cases |
|---|---|---|---|---|---|---|---|---|---|
| 1 Baseline | `20261124T203904Z` | `516df08`, before D-30 | 98% (167/170) | 96% (23/24) | 79% (38/48) | 52% (25/48) | 56% (5/9) | 2/6 runs, 7/28 checks | 100% (5/5) |
| 2 D-30 draft | `20261124T205300Z` | D-30 first version (uncommitted) | 98% (167/170) | 96% (23/24) | 92% (44/48) | 65% (31/48) | 80% (12/15) | 4/6 runs, 19/21 checks | 100% (5/5) |
| 3 D-30 | `20261124T210608Z` | `e8a39ee` | 98% (167/170) | 96% (23/24) | 85% (41/48) | 56% (27/48) | 67% (10/15) | 5/6 runs, 27/34 checks | 100% (5/5) |
| 4 D-31 draft | `20261124T213114Z` | `f43f797`: file-name inputs, listed per agent in the prompt | 98% (167/170) | 96% (23/24) | 81% (39/48) | 44% (21/48) | 83% (10/12) | 5/6 runs, 21/21 checks | 100% (5/5) |
| 5 D-31 | `20261124T215606Z` | `dca789e`: file-name inputs, listed once | 98% (167/170) | 96% (23/24) | 90% (43/48) | 56% (27/48) | 46% (6/13) | 5/6 runs, 30/34 checks | 100% (5/5) |
| 6 D-32 | `20261125T102400Z` | `c8b943e`: 2 instances per agent (prompt listed all 48) | 98% (167/170) | 100% (24/24) | 77% (37/48) | 44% (21/48) | 60% (6/10) | 5/6 runs, 29/34 checks | 100% (5/5) |
| 7 | `20261125T104120Z` | `0e1dbeb`: prompt lists each agent once | 98% (167/170) | 100% (24/24) | 85% (41/48) | 62% (30/48) | 69% (9/13) | 4/6 runs, 15/15 checks | 100% (5/5) |
| 8 final | `20261204T170446Z` | `48a7c2c`: declared input producers (D-34), explanations (D-33, D-35) | 98% (167/170) | 100% (24/24) | 83% (40/48) | 65% (31/48) | 60% (6/10) | 5/6 runs, 21/21 checks | 100% (5/5) |

A plan counts as exact only if the aggregating task (release gate, postmortem) depends on every other task. The
harness first omitted that rule from the exact-match count; all five reports were re-rendered from their stored
results after the fix, so every row uses the same definition. "End to end succeeded" counts runs that finished
successfully, whether or not the plan was exact; the checks column shows how much of the planted truth they found.

### What the numbers say

* **Computed agents (all runs).** Every item that should be flagged was, and nothing else was: in each run all 140
  expected items were found and no extra item was flagged. Three checks fail in every run, all on the delivery bundle:
  on seeds 1 and 3 the randomly generated deployments show the planted effect more weakly or strongly than the check's
  tolerance (e.g. checkout-web failed 2 of only 11 deployments on seed 1). The independent recomputation
  (`dora.reference`) passes on every seed, so the agent's arithmetic is right. These failures are left as found rather
  than widening the bands.
* **Rule planner.** 23 of 24 objectives produced the expected plan in runs 1-5. The miss (a vague request with only a
  Markdown document fell to the generic analysis template) was fixed in `09aa987`: 24 of 24 in runs 6 and 7.
* **LLM planner: what the evaluation found and what changed.**
  * Run 1 exposed forgotten dependencies, invented settings (one would have silently narrowed an access review), type
    slips and whole-task references. D-30 corrects or catches them.
  * Run 3 exposed text wired into a file-name input. D-31 (run 4) makes the compiler reject it, but run 4 showed
    that marking file-name inputs per agent in the prompt made the model add "load the file" tasks (all 6 non-vague
    delivery plans), so exact match fell to 44%. Run 5 lists them once in the rules instead: exact match recovered
    and invalid plans are now refused at planning time with a reason.
  * LLM-planned runs that finish successfully went from 2 of 6 (run 1) to 4-5 of 6 (runs 2-7); in run 7 every
    LLM-planned run that started passed all its checks, and the two plans that failed were refused at planning time.
  * Run 8 (final code, after D-34 wired declared inputs): 83% (40/48) plans produced, 65% (31/48) exact (the best on
    committed code), and 5/6 runs, 21/21 checks for LLM-planned runs end to end; the incident run, which failed 2 of 3 times in the demo
    rehearsal before D-34, passed all its checks.
  * Run 6 caught a regression from D-32: with two instances per agent the prompt listed all 48, and LLM exact match
    fell to 44%. Listing each agent once (run 7) restored it to 62%, the best of the runs on committed code
    (run 2, an uncommitted draft, reached 65%; runs differ by several points on the same code, see below).
  * Aggregator wiring is the one measure that is worst in run 5 (6 of 13 plans with an aggregator). The failure list
    shows the model leaving the postmortem or gate without some of its inputs; no planner change targeted this, and
    the corrections only add dependencies the model's own references imply.
* **Run-to-run variation is large.** Runs 2 and 3 used almost the same planner code yet differ by 9 points in exact
  match. Differences of that size between runs are not evidence on their own; the effects claimed above are the ones
  that show up as a consistent pattern in the failure lists (e.g. 6 of 6 plans with the same extra task).
* **The LLM planner remains behind the rule planner** on every measure and is weakest on vague requests (2 of 12 exact
  in run 5). Its remaining failures are mostly *valid but wrong* plans the checks cannot reject: in run 5 the model gave
  the change correlator no inputs (the task failed visibly) and fed code-quality findings into the release gate's
  `tests` input (same type; the gate then reported test checks as passing on the wrong evidence, caught by the
  `gate.blockers` check). This supports keeping the rule planner as the fallback (D-07); for these templated
  workflows the rule planner is the better choice.
* **Model-written text** (run 7): the design-doc summary states 4 to 6 of 7 key facts
  (mean 0.71); numbers absent from the document: 0 across 5 summaries; quotes found
  verbatim: 100%. Postmortem narratives contained 0 number(s) absent from the computed evidence
  across 5 narratives; that is the check that flags such numbers in the dashboard.
* **Faults.** All 5 injected faults surface as failures or as gaps the aggregator reports, in every run; none produced
  a fabricated result.
* **Timings** (run 7). Computed workflows finish in well under a second (release readiness, 7 tasks: median
  0.17 s). Workflows with a model call are dominated by it (incident: median
  4.5 s). LLM planning takes a median of 5.2 s against 24 ms for the rule planner.

## Routing study (D-32)

Does selection learn which agent instance to use? `python -m evaluation.routing_study` runs, in-process, the real
runtime, selector and metrics against the PostgreSQL test database, emptied before every repetition so each one starts
with no history. Two instances of the real Access Reviewer run a real access review of the committed sample. Instance A
is degraded by fault injection (labelled as simulated); B never is. 10 seeded repetitions per condition and
strategy; results: `evaluation/results/routing-20261124T230536Z/` (commit `f5ca06e` plus the D-32 changes,
committed together as `13f985b`).

Share of first choices on the healthy instance B, by blocks of 10 runs (mean over repetitions):

| Condition | greedy | thompson |
|---|---|---|
| A fails 50% from the start | 0.74 / 0.98 / 1.00 / 1.00 | 0.78 / 0.95 / 0.97 / 0.99 |
| Both healthy 20 runs, then A fails 80% | 0.00 / 0.00 / 0.29 / 0.99 / 1.00 | 0.43 / 0.46 / 0.68 / 0.92 / 0.97 |
| A 150 ms slower, never fails | 0.00 / 0.00 / 0.00 / 0.00 | 0.81 / 0.90 / 0.90 / 0.90 |

| Condition | strategy | first choices on A while degraded | first-attempt success | run success |
|---|---|---|---|---|
| a_unreliable | greedy | 2.8 | 0.97 | 1.00 |
| a_unreliable | thompson | 3.1 | 0.97 | 1.00 |
| a_breaks_later | greedy | 7.2 | 0.82 | 1.00 |
| a_breaks_later | thompson | 4.3 | 0.88 | 1.00 |
| a_slow | greedy | 40 | 1.00 | 1.00 |
| a_slow | thompson | 4.9 | 1.00 | 1.00 |

What it shows:

* **Greedy cannot learn what it never tries.** With A only slower, greedy chose A in every run of every repetition:
  B had no latency history, so A's latency was compared only with itself and looked typical. Thompson tried B and
  moved to it (0.9 ms against 160.6 ms median
  first-attempt time).
* **When A breaks mid-way, Thompson adapts faster** (4.3 first choices on the
  broken instance per sequence against 7.2), because it already has evidence about B.
  Its cost: while both are healthy it splits work between them, which is harmless here.
* **Failover keeps runs succeeding** (run success 1.00 in every condition): a failed
  attempt moves to the other instance, which also gives that instance a track record, so even greedy learns quickly
  when A *fails* (as opposed to being slow).
* **Limitation found:** in 1 of 10 repetitions of the slow-instance condition Thompson also stayed on A
  after run 10. Only reliability is sampled; latency uncertainty is not, so once a slow instance has a long perfect
  record an untried instance is rarely sampled above it. Sampling latency too (or an optimistic latency prior for
  instances without history) is the fix.
* Both instances run the same code, so this measures routing, not agent quality. On the live stack the long existing
  history of instance 1 makes it the strong favourite; degrading *it* is what demonstrates the shift (README, demo).

### Caveat on the planner changes

The D-30/D-31 changes were chosen by looking at failures on these same 24 objectives; there is no held-out set of
objectives. The deterministic corrections are general (they apply to any plan), but the one prompt change (run 4 to
run 5) was selected on this data and may not transfer. A held-out set of objectives is the next step for the planner
evaluation.
