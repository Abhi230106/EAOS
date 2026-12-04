# Plan for the final days (written 2026-11-25, night)

Deadline: about 4 days from 2026-11-25, so **submission around 2026-11-29**. (Day labels corrected on 2026-11-25: Day 1 is 25 Nov; the machine clock confirmed the date.) Rule for these days: **no new big
features.** Finish, verify, document, rehearse. Every item has a "done when" so progress is checkable.

## State at the end of 2026-11-25

* Everything committed (last commit `717f739`); Docker stack running and healthy (smoke test 13/13).
* Tests: 223 backend, 27 frontend, 18 evaluation harness, all passing.
* Done: Part I stages 0-11, API-key auth (D-28), evaluation harness + 5 committed runs (D-29..D-31), two instances per
  agent with Thompson-sampling routing, failover and fault injection + routing study (D-32).
* Not yet checked by eye: the new *Fault injection* card on the Agent page (covered by component tests only; the
  automated browser sign-in was blocked because it needed the API key).

## Progress

| Date | Done | Notes |
|---|---|---|
| 2026-11-25 | Day 1 items 2-6 | **Fresh clone** (item 2): works from the README on a new database (smoke 13/13, LLM path OK); found and fixed two gaps (the example API key was accepted; key generation needed backend packages), plus settings errors no longer echo values (`c1303bc`). **Re-verified** (3): 225 backend, 27 frontend, 18 harness tests. **Architecture doc** rewritten to match the code (4, `67b93fd`). **Diagrams** (5): five generated SVGs, checked by eye (`26dfa27`). **Rule-planner miss** fixed (6, `09aa987` + `c8b943e`). Item 1 (owner looks at the Fault injection card) still open. **Evaluation runs 6 and 7**: run 6 caught a D-32 regression (the LLM prompt listed all 48 instances; LLM exact 44%), fixed in `0e1dbeb`; run 7 on the final code: rule planner 24/24, LLM 85% produced / 62% exact, detection 167/170, faults 5/5 (docs/evaluation.md). |

## Open question for the owner (ask first thing)

* **Does the college have a report template or format?** (chapters, page limit, citation style, Word or PDF, plagiarism
  check). The report plan below assumes a standard final-year structure until answered.
* Is there a GitHub repository to push to? (CI only makes sense with one; never push without asking.)

## Day 1 — 2026-11-25: make sure it works anywhere, and fix the docs that are stale

| # | Task | Est. | Done when |
|---|---|---|---|
| 1 | Owner checks the Fault injection card in the dashboard (2 min) | 0.1 h | card visible on `agent-access-reviewer`, Apply/Clear work |
| 2 | **Fresh-clone check**: clone into a new folder, `cp .env.example .env`, generate a key, `docker compose up -d --build`, smoke test, sign in, run one scenario | 2 h | works from a clean clone with only the README; every gap fixed in the README |
| 3 | Re-verify after the fresh clone: full backend, frontend, harness tests; `python -m evaluation.run --seeds 2 --no-llm` | 0.5 h | all green, numbers match docs/evaluation.md |
| 4 | **Rewrite `docs/architecture.md`** to describe what was built (it still describes the original target design) | 3 h | every section matches the code; links to decisions D-01..D-32 |
| 5 | Diagrams for the report and slides: system architecture, run lifecycle (task states), planning pipeline (LLM -> corrections -> compiler -> repair -> fallback), routing (eligibility -> ranking -> Thompson -> failover), evaluation method | 2 h | SVG/PNG files in `docs/diagrams/`, readable in light and dark |
| 6 | Small fix (optional, 1 h): rule planner treats a vague request with only a Markdown document as a summary request (the one rule-planner miss, 23/24) | 1 h | test added; quick evaluation shows 24/24 |

## Day 2 — 2026-11-26: the report (draft)

| # | Task | Est. | Done when |
|---|---|---|---|
| 7 | Report outline in the college format (or the standard one below) | 0.5 h | owner approves outline |
| 8 | Draft chapters: Introduction and problem; literature/related work (agent frameworks, orchestration, bandit routing, LLM planning); requirements; architecture and design (from docs + diagrams); implementation (per module); testing; evaluation (from docs/evaluation.md, numbers copied only from committed results); limitations; future work (Part II roadmap) | 6 h | full draft exists; every number traceable to a results file |
| 9 | Screenshots for the report: overview, workflow builder, live run graph, routing inspector, agent page with fault injection, evaluation tables | 1 h | images in `docs/screenshots/` |

## Day 3 — 2026-11-27: finish the report, make the slides, prepare the demo

| # | Task | Est. | Done when |
|---|---|---|---|
| 10 | Revise the report with the owner's comments; references; abstract; proofread | 3 h | owner signs off |
| 11 | Slides (12-15): problem, architecture, live demo plan, planning safety, routing learning, evaluation results, limitations, future work | 2 h | deck exported |
| 12 | **Demo script** with timings and a fallback (screenshots / recorded video if the laptop or Ollama misbehaves) | 1 h | script in `docs/demo-script.md`; backup recording made |
| 13 | Viva preparation: likely questions and honest answers (see list below) | 1 h | `docs/viva-notes.md` |

## Day 4 — 2026-11-28: rehearse and buffer

| # | Task | Est. | Done when |
|---|---|---|---|
| 14 | Full rehearsal of the demo on a cold start (reboot, `docker compose up`, Ollama running, sign in) | 1 h | demo runs end to end within the time limit twice |
| 15 | Final checks: `git status` clean, all tests, smoke test, no secrets in the repo (`.env` ignored), README accurate | 0.5 h | checklist ticked |
| 16 | Buffer for anything that slipped | rest | — |

## Nice to have, only if a day finishes early (in this order)

1. Routing: sample latency as well as reliability (fixes the 1-in-10 case where Thompson stays on a slow instance). About 2 h including re-running the routing study.
2. CI workflow (GitHub Actions) if a repository exists. About 1 h.
3. Design-doc summary keeps fewer than half of the key facts; a prompt asking to keep concrete figures, then re-measure. About 1 h. Note the overfitting risk (same document).

## Not doing before submission (future work in the report)

Distributed workers and resumable runs, roles/SSO and tenant isolation, human approval gates, MCP tools, remote HTTP
agents, persistent memory, real-world data evaluation, load testing.

## Likely viva questions (prepare honest answers)

* Where is the AI? (LLM planning with validation, summaries, postmortem narratives; computed agents by design; evaluation shows why LLM output must be checked.)
* Why is the LLM planner worse than the rule planner, and why keep it? (Run 8: 65% vs 100% exact, 83% vs 100% of plans produced; the rule planner is the fallback; LLM handles requests no template covers.)
* All data is synthetic: how do you know it works? (Planted ground truth makes accuracy measurable; fresh noise seeds; limits stated.)
* Are the two agent instances really different? (Same code; differences come from runtime conditions, created in tests by labelled fault injection; the study measures routing, not agent quality.)
* What happens if the server restarts mid-run? (Run marked FAILED, not resumed; distributed workers are future work.)
* Security? (API keys, digests only, throttling, production guard; no TLS/SSO yet.)

## Working rules for these days

* Run the relevant tests after every change; re-run the smoke test after every rebuild.
* Numbers in the report come only from committed `evaluation/results/*` files.
* Ask the owner only for real decisions or permissions (downloads, pushes, the report format).
* Keep `docs/implementation-status.md` and this plan's checkboxes current; commit at the end of every task.
