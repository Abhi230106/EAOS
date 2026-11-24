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

See the latest `evaluation/results/*/report.md`. Summary of the run committed with this document:

<!-- results summary inserted below after each full run -->
