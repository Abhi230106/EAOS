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
* Routing quality is not measured here: in Part I each capability has one agent, so selection has nothing to choose
  between. A study with competing agents of different reliability is Part II work (roadmap item 11).

## Results

Three full runs are committed under `evaluation/results/`: the baseline, an intermediate run after the first planner fixes (D-30), and the final run on the committed code after one more fix.

| Run | Detection checks | Entity precision / recall | Rule planner exact | LLM plans produced | LLM exact | LLM aggregator wired | LLM end to end | Fault cases |
|---|---|---|---|---|---|---|---|---|
| Baseline (`20261124T203904Z`, 516df08 (before D-30)) | 98% (167/170) | 1.00 / 1.00 | 96% (23/24) | 79% (38/48) | 52% (25/48) | 56% (5/9) | 2/6 runs; 7/28 checks | 100% (5/5) |
| Intermediate (`20261124T205300Z`, D-30 first version, uncommitted) | 98% (167/170) | 1.00 / 1.00 | 96% (23/24) | 92% (44/48) | 65% (31/48) | 80% (12/15) | 4/6 runs; 19/21 checks | 100% (5/5) |
| Final (`20261124T210608Z`, e8a39ee) | 98% (167/170) | 1.00 / 1.00 | 96% (23/24) | 85% (41/48) | 58% (28/48) | 67% (10/15) | 5/6 runs; 27/34 checks | 100% (5/5) |

All figures are copied by a script from the three `results.json` files; the generated `report.md` next to each has the
detail. Each run: 5 noise seeds, 2 LLM samples per objective, local `qwen2.5:7b`, about 10 minutes on the development
laptop.

### What the numbers say

* **Computed agents.** Every item that should be flagged was, and nothing else was (in each run all 140 expected items were
  found and no extra item was flagged). Three checks fail in every run, all on the delivery bundle: on seeds 1 and 3 the
  randomly generated deployments express the planted effect more weakly or strongly than the check's tolerance (e.g.
  checkout-web failed 2 of only 11 deployments on seed 1). The independent recomputation (`dora.reference`) passes on
  every seed, so the agent's arithmetic is right; these failures are left in as found rather than widening the bands.
* **Rule planner.** 23 of 24 objectives produce the expected plan. The miss: a vague request with only a Markdown
  document is not recognised as a summary request and falls back to the generic analysis template.
* **LLM planner.** The baseline run exposed forgotten dependencies, invented settings (one would have silently narrowed
  an access review) and type slips; D-30 corrects or catches them. LLM-planned runs that succeed end to end went from
  2 of 6 to 5 of 6. Plan-level numbers moved less clearly: the intermediate and final runs differ by several points with
  the same planner code, so differences of that size are within the model's run-to-run variation at this sample size.
  It stays well behind the rule planner on every measure and is weakest on vague requests. This supports keeping
  `auto` mode's fallback to the rule planner (D-07).
* **Remaining LLM failure mode.** In the final run the model wired the cost task's text summary into the capacity task's
  `source` input. The types match (both strings) but `source` must be a file name, so the run failed visibly at
  execution. Fix: let agents mark artifact-name inputs in their schemas so the compiler can reject such wiring.
* **Model-written text** (final run): the design-doc summary states 1 to 6 of 7 key facts
  (mean 0.43), and never states a number absent from the document; every quote checked was verbatim.
  Postmortem narratives contained 1 number(s) not found in the computed evidence across 5
  narratives; that check is what flags them in the dashboard.
* **Faults.** All 5 injected faults surface as failures or as gaps the aggregator reports; none produced a fabricated
  result.
* **Timings.** Computed workflows finish in well under a second of run time (release readiness: 7 tasks, median
  0.17 s); workflows with
  a model call are dominated by it (incident: median 3.8 s). LLM planning takes a median of
  5.8 s against
  25 ms for the rule planner.

