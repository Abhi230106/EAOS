# EAOS: the complete expert guide

Read this once from top to bottom, then use sections 18-22 as a dictionary and a revision sheet.
Every number here comes from the code or from the committed evaluation results.

**Contents**
1. The project in 60 seconds
2. The story: problem, idea, how it was built
3. The big picture: the parts of the system
4. The life of one request, step by step (the most important section)
5. Planning in depth
6. Routing (agent selection) in depth
7. The runtime in depth
8. Shared memory: context, artifacts and inputs
9. Provenance and plain-language explanations
10. All 24 agents and what they compute
11. The 7 workflows and the 50 scenarios
12. The dashboard, screen by screen
13. Security
14. Observability (seeing what the system does)
15. Evaluation and results
16. The technology stack, one by one
17. Computer science and AI terms
18. Software-company terms (SRE, DevOps, release, security, cost, compliance)
19. Statistics terms used by the agents
20. Everyday abbreviations (TL;DR and friends)
21. EAOS's own vocabulary
22. Likely viva questions with answers
23. Numbers cheat sheet

---

## 1. The project in 60 seconds

**EAOS = Enterprise Agent Orchestration System.**

A software company has many jobs that need checking: "is this release safe to ship?", "why did the
payments service go down?", "what is driving our cloud bill?", "who still has admin access without
two-factor login?". Each job can be done by a specialised program called an **agent**.

EAOS is the layer that sits above many agents and manages them. You give it an **objective** in plain
English plus some **files** (logs, test reports, billing exports...). EAOS then:

1. **Plans**: breaks the objective into tasks and decides their order (a task graph).
2. **Checks the plan**: rejects anything that cannot run correctly.
3. **Routes**: for each task, picks the best agent instance, and learns from results which instance is reliable.
4. **Runs**: executes tasks in parallel, with timeouts, retries and failover, and streams every event live.
5. **Explains**: shows exact computed results, plus an AI-written plain-language explanation that is clearly labelled.

Two ideas make it stand out:
- **Computed vs AI-written is always separated and labelled** (provenance). Facts come from deterministic code; the language model only plans and writes explanations.
- **Everything is measured.** No number on the dashboard or slides is invented.

It has 24 agents (48 running instances), 61 capabilities, 7 workflows, 50 ready-made scenarios, a web dashboard, and an evaluation harness.

---

## 2. The story: problem, idea, how it was built

**The problem.** Companies are building many AI agents, but each is built in isolation: its own
hand-written workflow, its own way of calling tools, no shared memory, no common monitoring, and no
way to swap out an agent that is failing. There is no single platform to orchestrate, coordinate,
monitor and manage the lifecycle of many agents together.

**The idea.** Build that platform, an **orchestration layer**, the way a cloud platform manages many
servers: a registry of who exists and what they can do (capabilities), a planner, a scheduler that
picks who does what, a runtime that executes and recovers from failures, and full records of everything.

**How it was built.**
- Phase 1 started as a prototype (built in Google Antigravity). An audit found parts of it were fake (hardcoded numbers and confidences). It was then evolved, not rewritten, into a real system.
- Every important design choice is written down as a **decision record** (D-01 ... D-36) in `docs/decisions.md`, with the problem, the choice and the reason.
- Rule of the project: **no fabricated values**. If a number is shown, it was computed or measured.

**Who uses it.** Software teams: SRE (site reliability), release managers, engineering leads, FinOps
(cloud cost), security and compliance teams.

---

## 3. The big picture: the parts of the system

The system runs as **three Docker containers** (plus the local model):

| Container | What runs in it | Port |
|---|---|---|
| `web` | The dashboard (React app) served by **nginx**, which also forwards `/api` calls to the API | 8080 |
| `api` | One **FastAPI** Python process: the whole control plane and runtime | 8001 |
| `postgres` | **PostgreSQL 17** database: everything is stored here | 5433 (on your machine) |
| (outside Docker) | **Ollama** running the **qwen2.5:7b** language model locally | 11434 |

Inside the API process, from top to bottom:

| Part | Folder | Job |
|---|---|---|
| API layer | `api/` | HTTP endpoints (`/api/v1/...`) and WebSocket streams; checks the API key |
| Registry | `registry/` | Knows every agent, its contract and capabilities; runs health checks |
| Planner | `planning/` | Turns an objective into a plan (rule planner or LLM planner) |
| Plan compiler | `compiler/` | Validates the plan and turns it into a task graph (DAG) |
| Selection | `selection/` | Chooses which agent instance runs each task (routing) |
| Runtime | `runtime/` | Executes the graph: parallelism, timeouts, retries, failover, cancel |
| Agents | `agents/` | The 24 workers that do the actual analysis |
| Tool Fabric | `tools/` | The only way agents can use tools; each agent may only use its permitted tools |
| Model gateway | `llm/` | The only way anything calls a language model; logs every call |
| Context | `context/` | Shared, versioned memory for one run |
| Telemetry | `telemetry/` | Events, live streaming, tracing (OpenTelemetry), logs |
| Database layer | `db/` | Tables, repositories, migrations |
| Reporting | `reporting/` | Plain-language explanations |

**Control plane vs data plane.** The *control plane* decides (planning, routing, policies). The
*data plane* (here: runtime + agents) does the work. EAOS has both in one process.

**The 13 database tables:** `agents`, `agent_capabilities`, `agent_health_checks`, `llm_usage`, `runs`,
`run_tasks`, `task_attempts`, `selection_decisions`, `execution_events`, `context_entries`, `workflows`,
`workflow_tasks`, `datasets`.

---

## 4. The life of one request, step by step

Example: in the Workflow Builder you choose *Release 1.5.0: full go / no-go* and click *Preview plan*, then *Run this plan*.

1. **The dashboard loads the scenario.** `GET /api/v1/scenarios/s09` returns the objective, the 10
   release files (git log, JUnit XML, test history, requirements.txt, package.json, advisories, two
   Python files, two OpenAPI specs) and the list of problems planted in them (ground truth).
2. **Preview plan** sends `POST /api/v1/plans` with the objective, files and planner mode.
   - The request carries the API key (`Authorization: Bearer ...`). The API checks it against hashed keys.
   - Pydantic validates the request body.
3. **Planning.** In *rule* mode the rule planner matches keywords ("release", "ship", "go/no-go") and
   the file names to the release-readiness template. In *auto* mode the LLM writes the plan and EAOS
   checks it (section 5).
4. **Compiling.** The compiler checks the plan: no cycles, every task has a runnable agent, inputs
   exist and have the right type, findings come from the right kind of step. It returns the plan plus
   warnings. **Nothing has run yet.**
5. **Run this plan** sends `POST /api/v1/runs`. A **run** row and one **run_task** row per task are
   saved; the files are stored as run **artifacts**. Event `RUN_CREATED`.
6. **The runtime starts.** Tasks with no dependencies become `READY`. Here six checks are independent,
   so they start in parallel (limited by *max parallel*, default 4, and by each instance's slots).
7. **Routing for each task.** The selector finds eligible instances (e.g. `agent-test-reliability` and
   `agent-test-reliability-2`), scores them, uses Thompson sampling, picks one, and saves a
   **selection decision**. Event `AGENT_SELECTED`.
8. **An attempt runs.** The agent reads its inputs and files, calls its permitted tool (e.g. the
   security tool) through the Tool Fabric, and returns a `summary`, `findings` and `findings_kind`. The
   output is validated against the agent's output schema. A timeout (60 s default) applies.
   Event `TASK_STARTED`, then `TASK_SUCCEEDED`.
9. **If it fails** with a retryable error, it is retried with backoff, or moved at once to the other
   instance (failover). If it fails for good, every task that depends on it becomes `BLOCKED`.
10. **The release gate** waits for the six checks, takes their findings through its inputs, applies
    its rules and decides **NO-GO**, listing which rules failed.
11. **The run finishes**: `SUCCEEDED`, `PARTIALLY_SUCCEEDED` (some optional parts failed) or `FAILED`.
    Event `RUN_FINISHED`. Every event was streamed live to the browser over a WebSocket and is stored
    in `execution_events` (the audit log).
12. **Explain this run in plain language** sends the computed summaries to the local model, which
    writes a headline, overview, next steps and per-task explanations. Numbers it writes that are not
    in the facts are listed as unverified. It is stored next to the results, labelled AI-written.

---

## 5. Planning in depth

**A plan** = an objective + a list of tasks. Each task has: a `key` (name), a `title`, the
`required_capabilities` (what kind of agent it needs), `depends_on` (which tasks must finish first),
`inputs` (values or references to other tasks' outputs), and `optional` (whether the run can go on
without it).

**Planner modes** (chosen in the Workflow Builder):
- **rule**: deterministic keyword templates (`planning/workflows.py`). Fast (milliseconds), no model, always the same answer.
- **auto**: the LLM writes the plan; EAOS checks it; one repair round; if still wrong, the rule planner takes over and the reason is recorded (`fallback_reason`).
- **llm only**: like auto but fails instead of falling back (used in evaluation).

**What the LLM planner does, in order:**
1. **Prompt**: the objective, a description of the dataset (column names and row count, never the rows), the file names, and the list of agents with their capabilities and inputs (each agent listed once).
2. **Draft**: the model returns JSON matching a schema (`PlanDraft`).
3. **Deterministic corrections** (each one is recorded and shown to the user):
   - add a missing dependency when a task refers to another task's output (D-30);
   - drop invented literal values that are neither a file name nor something the user wrote (D-30);
   - "task name" used as a value means "that task's findings";
   - one string where a list is expected becomes a one-item list; "5" where a number is expected becomes 5;
   - a file name placed in an input that does not take a file is dropped (D-36);
   - an empty input that declares its producer (`x-eaos-from`) is wired to the only step that produces it (D-34).
4. **Compiler checks** (`check_plan`): unique keys, known dependencies, **no cycles**, every capability is declared by some agent and some runnable agent has all of a task's capabilities, no duplicate tasks, inputs accepted by the agent, references point to outputs of the right type, file inputs name real files, findings come from the right kind of step.
5. **Repair**: the list of issues goes back to the model once.
6. **Fallback**: if still invalid, the rule plan is used and the reason recorded.

**Why not trust the LLM?** A 7-billion-parameter local model writes the exact right plan only 65% of the time (rule planner: 100%). So the AI's plan is a *suggestion that must pass checks*.

---

## 6. Routing (agent selection) in depth

**Instances.** Every agent runs as 2 instances, e.g. `agent-release-gatekeeper` and
`agent-release-gatekeeper-2`. Same code, but separate registry entries with their own slots, health and
history, like two replicas of a service. That gives choice and failover.

**Stage 1: eligibility.** An instance can be chosen only if it:
- declares **every** capability the task requires;
- is enabled and not OFFLINE;
- has not already failed this task (so a retry goes somewhere new).

**Stage 2: ranking**, a weighted score:

`score = 0.40 × capability + 0.25 × reliability + 0.15 × availability + 0.20 × performance`

| Feature | Meaning |
|---|---|
| capability (0.40) | how well the instance's capabilities fit the task |
| reliability (0.25) | success rate from the last 50 attempts (with a prior) |
| availability (0.15) | how much free capacity (concurrency slots) it has now |
| performance (0.20) | how fast it has been (latency from history) |

**Reliability with a prior.** Reliability = (successes + 2) / (attempts + 4). The "+2 / +4" is a
**Beta(2, 2) prior**: a new instance with no history starts at 0.5 instead of 0 or 1, and a few results
cannot swing it to an extreme.

**Thompson sampling (default strategy).** Instead of using that average, the selector draws a random
reliability from each instance's **Beta(successes + 2, failures + 2)** distribution and uses the
sampled value.
- An instance with lots of good history has a narrow distribution near its true rate: it wins most draws.
- An instance with little history has a wide distribution: it sometimes draws high and gets tried.
- That is **exploration vs exploitation**: try uncertain options sometimes, use the known-best mostly.

Worked example: copy A has 50 successes out of 50, so Beta(52, 2), a sample near 0.96. Copy B has 3 of
3, so Beta(5, 2), samples spread from about 0.4 to 0.98. B wins only when its draw is unusually high,
so it is chosen rarely. That is why "B is rarely chosen" on a healthy system.

**Greedy** (the alternative) always uses the average, so it never tries the lower-ranked instance and
cannot discover that it is better. The routing study shows greedy staying on a 150 ms slower instance
in 100% of runs, Thompson in only 12%.

**Failover.** If an attempt fails with a retryable error and another eligible instance has not failed
this task, the retry goes there immediately (no waiting), recorded as a new selection decision with
`failover: true`.

**Fault injection.** On an agent's page an operator can make one instance fail a percentage of
attempts and/or add latency (`PUT /api/v1/agents/{key}/fault`). Injected failures are real failed
attempts, so routing reacts, but they are always labelled `"injected": true` / "simulated fault". Faults
live in memory and clear on restart.

**Selection decision record.** For every choice EAOS stores all candidates, their features, scores, the
strategy used, the posterior mean and the sampled value. The Routing Inspector shows this.

---

## 7. The runtime in depth

**DAG (directed acyclic graph).** Tasks are nodes; "depends on" is an arrow. *Acyclic* = no loops, so
there is always an order to run them. Independent tasks run in parallel.

**Task states:**

| State | Meaning |
|---|---|
| PENDING | waiting for dependencies |
| READY | dependencies done, waiting for a slot |
| RUNNING | an attempt is executing |
| RETRYING | failed with a retryable error, waiting for backoff |
| SUCCEEDED | done, output valid |
| FAILED | failed for good |
| TIMED_OUT | exceeded its time limit |
| CANCELLED | the user cancelled the run |
| BLOCKED | a task it depends on did not succeed, so it never ran |

Only allowed transitions are accepted (e.g. PENDING to READY, RUNNING to SUCCEEDED). Anything else
raises `INVALID_STATE_TRANSITION`.

**Run states:** PENDING, RUNNING, SUCCEEDED, PARTIALLY_SUCCEEDED (finished, but some tasks did not
succeed), FAILED, CANCELLED.

**Attempts.** Each try of a task is an *attempt* (`task_attempts` table) with its agent, start time,
duration, state and error.

**Retry policy** (per agent, defaults): up to **3 attempts**, **exponential backoff** starting at
**0.5 s** and doubling, with **jitter** (random spread so retries do not all happen at once). Only
retryable errors are retried: `TIMEOUT`, `AGENT_ERROR`, `PROVIDER_UNAVAILABLE`. Bad input
(`INVALID_INPUT`) is never retried, since it would fail again.

**Timeout**: 60 s per attempt by default (configurable per agent/task).

**Honest failure.** A failed required task makes its dependents `BLOCKED` with `DEPENDENCY_FAILED`.
Nothing is ever marked successful when it was not.

**Optional tasks.** An aggregator like the release gate can still decide when an optional input is
missing, and it reports that gate as "not evaluated" (never as passed).

**Restart behaviour (known limit).** It is a single process. If it restarts, in-progress runs are marked
failed ("the API process stopped while this run was in progress; it was not resumed").

**Error codes** you may see: `INVALID_INPUT`, `OUTPUT_VALIDATION_FAILED`, `TOOL_NOT_PERMITTED`,
`INVALID_PLAN`, `NO_ELIGIBLE_AGENT`, `TIMEOUT`, `AGENT_ERROR`, `PROVIDER_UNAVAILABLE`, `CANCELLED`,
`DEPENDENCY_FAILED`, `INVALID_STATE_TRANSITION`, `NOT_FOUND`, `CONFLICT`, `UNAUTHORIZED`,
`RATE_LIMITED`, `DATABASE_UNAVAILABLE`, `INTERNAL`.

**Events** (stored and streamed): `RUN_CREATED`, `RUN_STARTED`, `TASK_READY`, `AGENT_SELECTED`,
`TASK_STARTED`, `TASK_RETRYING`, `TASK_SUCCEEDED`, `TASK_BLOCKED`, `TASK_CANCELLED`, `AGENT_EVENT`,
`TASKS_UNSUCCESSFUL`, `RUN_FINISHED`. Each has a sequence number (`seq`).

---

## 8. Shared memory: context, artifacts and inputs

- **Artifact**: an input file attached to a run (e.g. `app.log`). Agents read it by name.
- **Dataset**: one CSV for the data-analysis workflow (e.g. `incident_telemetry.csv`).
- **Context**: each task's output is saved as a **versioned context entry** for that run. Later tasks
  read it only through their declared inputs.
- **Input reference**: `{"ref": "tests.findings"}` means "the findings of task `tests`". Agents never
  go looking through other tasks' outputs; they only get what the plan passes them. This keeps data
  flow explicit and checkable.
- **Declared producer** (`x-eaos-from`): an input says which capability should produce it (e.g. the
  gate's `tests` input must come from `test_analysis`). The compiler rejects wrong wiring.
- Long-term memory across runs (a vector store) is future work.

---

## 9. Provenance and plain-language explanations

**Provenance** = where a piece of information came from. Every output has `findings_kind`:
- `computed`: deterministic code over the real files. The source of truth.
- `model_generated`: written by the language model. Always labelled *AI-written* (purple in the UI).
- `mixed`: both, kept in separate fields (e.g. the postmortem: computed timeline + AI summary).

**Number checking.** When the model writes text, every number in it is compared with the numbers in
the facts it was given. Numbers not found are listed as `unverified_numbers`.

**Three AI writing features:**
1. **Run explanation** (D-33): headline, overview, next steps, and per task "what was checked / found / why it matters". Stored as the context entry `_explanation`. The status shown is the computed task state, never an AI judgement (the AI once called a critical vulnerability "good", so AI status labels were removed).
2. **Page explanations** (D-35): every page has *Explain ... in plain language*; `POST /api/v1/explain {topic, facts}`. Not stored, since page figures change.
3. **Request reader** (D-36): `POST /api/v1/scenarios/interpret` matches a typed request to one of the 50 scenarios and rewrites it as a clear objective.

---

## 10. All 24 agents and what they compute

Agents marked **(AI)** call the language model for part of their output. Everything else is computed.

### A. Production reliability (SRE): incident investigation
| Agent | Reads | Computes |
|---|---|---|
| **Log Intelligence** | application logs | counts by level and service; **message templates** (masks IDs, numbers, IPs to group similar lines); top errors; per-minute errors; **error bursts** (minutes above mean + 3 standard deviations) |
| **SLO & Error-Budget Analyst** | request metrics CSV | availability and latency vs **SLO** targets, **error budget** used, **burn rates**, alert status: page if the 1 h and 5 min burn are both 14.4x or more (fast burn), or the 6 h and 30 min burn are both 6x or more (slow burn), from the Google SRE Workbook ch. 5; status *breached* if 100% of the budget is used or a fast-burn page fires, *at risk* at 50% or a slow-burn page |
| **Change Correlation** | deploys CSV + incident start time | ranks changes as **candidate root causes** by same service (or a declared dependency) and how soon before onset (strong = same service within 30 min; window 120 min before to 2 min after); says "correlation, not proof". Sample answer: **D-1043**, 2 minutes before the error burst |
| **Postmortem Writer (AI)** | findings of the three above | **blameless postmortem**: computed timeline, impact, causes, plus an AI summary and action items (numbers checked) |

### B. Release engineering: "can we ship?"
| Agent | Reads | Computes |
|---|---|---|
| **Change Risk Analyst** | `git log --numstat` | churn per file, **hotspots** (often changed and heavily changed files), authors per file, risky commits. Sample: 36 commits, 5 high-risk, hotspot `payments/charge.py` |
| **Test Reliability Analyst** | JUnit XML + test history | pass/fail/skip, failing tests, slowest tests, **flaky tests** (passed and failed on the same commit). Sample: 10 tests, 2 failed, 1 flaky |
| **Dependency & Vulnerability Auditor** | requirements.txt, package.json, advisories | unpinned versions, conflicts, matches against known **vulnerabilities** by version range. Sample: 1 critical + 1 high. Without an advisory file it says matching was *not performed* (no internet lookups) |
| **Secret Scanner** | code, config, logs | leaked credentials (AWS keys, tokens, private keys, JWTs, passwords in connection strings, high-**entropy** strings); always masked. Sample: 3 secrets |
| **Code Quality Analyst** | Python files | per function: **cyclomatic complexity** (flag > 10), length (> 60 lines), parameters, nesting, bare `except`, `eval`. Sample: complexity 15 |
| **API Contract Guardian** | two OpenAPI specs (old, new) | **breaking changes** and the required **semver** bump. Sample: 3 breaking changes, needs a major bump, but 1.4.0 to 1.5.0 is only minor |
| **Release Gatekeeper** | findings of the six above + policy | **GO / NO-GO / GO-WITH-RISKS** from explicit gates; each gate shows value, threshold and result; a gate without evidence is "not evaluated". Sample: **NO-GO** |

### C. Delivery, cost and capacity
| Agent | Reads | Computes |
|---|---|---|
| **DORA Metrics Analyst** | deployments CSV (+ incidents CSV) | the four **DORA metrics**: deployment frequency, lead time for changes, change failure rate, time to restore, each placed in a performance band |
| **Cloud Cost (FinOps) Analyst** | billing export CSV | cost by service and team, change over time, **daily cost anomalies** (robust z-score), untagged/unallocated cost, idle resources |
| **Capacity Planner** | utilisation time series | linear trend (least squares) with **R²**, **days until 85%** with a 95% range; poor fits are reported as not forecastable |

### D. Security and compliance
| Agent | Reads | Computes |
|---|---|---|
| **Access Reviewer** | IAM export CSV | **dormant accounts**, privileged accounts without **MFA**, **separation-of-duties** conflicts, terminated employees still active, shared accounts. Evidence for **SOC 2 / ISO 27001** |

### E. Data and incident analysis (one CSV dataset)
| Agent | Computes |
|---|---|
| **Data Analyst** | schema, per-column statistics, missing values (profiling) |
| **Data Quality** | completeness, duplicates, constant or mixed-type columns |
| **Anomaly Detection** | outliers by **z-score** (abs(z) of 3 or more) and **IQR** rule |
| **Statistical Analysis** | per-component statistics, **Pearson correlations** |
| **Verification** | independent re-check with the **modified z-score** (median/MAD, threshold 3.5). Uses different statistics, so agreement is real evidence |
| **Risk Analysis** | severity bands (score of 10 or more critical, 6 or more high, 3.5 or more medium), ranks components, suggests actions from facts |
| **Research (AI)** | possible causes and what to check, labelled |
| **Report (AI narrative)** | computed facts + labelled narrative, number-checked |
| **Text Summarizer (AI)** | summary and key points of a document; quotes checked against the document |

**Which agents use AI: 4** (Research, Report narrative, Postmortem narrative, Text Summarizer). The
model also powers the AI planner, the explanations and the request reader.

**What every agent must do** (the contract): declare its capabilities, input schema, output schema,
permitted tools, timeout and retry policy; read inputs only from its task context; call tools only via
the Tool Fabric and models only via the gateway; return `summary`, `findings` and an honest
`findings_kind`.

---

## 11. The 7 workflows and the 50 scenarios

| Workflow | Agents (‖ = in parallel, → = then) |
|---|---|
| Incident analysis (dataset) | Data Analyst → Anomaly ‖ Statistics → Verification ‖ Research → Risk → Report |
| Production incident investigation | Log Intelligence ‖ SLO Analyst → Change Correlation → Postmortem Writer |
| Release readiness | Change Risk ‖ Tests ‖ Dependencies ‖ Secrets ‖ Code Quality ‖ API Guardian → Release Gatekeeper |
| Engineering performance | DORA Analyst |
| Cost and capacity | FinOps Analyst ‖ Capacity Planner |
| Access review | Access Reviewer (+ Secret Scanner on configs) |
| Document summary | Text Summarizer |

**Sample data** is synthetic (made up on purpose) with **planted problems** (ground truth), so accuracy
can be measured exactly. Six bundles: production_incident, release_readiness, delivery_performance,
cloud_cost_capacity, access_review, design_doc_summary, plus three dataset CSVs.

**50 scenarios** (D-36) in 8 groups: Production incidents (8), Release engineering (12), Delivery (5),
Cost and capacity (6), Access and compliance (6), Documents (4), Data analysis (6), Cross-domain
AI-planned (3). Each scenario is an objective + a whole bundle, a subset of its files, a dataset, or
files from two bundles. 45 use the rule planner, 5 the AI planner. Or type your own request and the AI
matches it.

---

## 12. The dashboard, screen by screen

| Screen | What it shows |
|---|---|
| **Overview** | runs by state, runs in the last 24 h, run duration p50/p95, attempt success rate, attempt duration p50/p95, agents online, LLM calls and tokens. All database aggregates |
| **Agents** | all 48 instances: status, reliability, latency, samples |
| **Agent page** | contract (capabilities, inputs, outputs, tools), reliability, p50 latency, samples, in flight, recent attempts, health checks, fault injection |
| **Workflow Builder** | scenario / typed request, objective, files, dataset, planner, max parallel, weight override; preview of the validated plan as a graph |
| **Execution Monitor (run page)** | live task graph, task table, event log, task details in readable form, plain-language explanation, download report |
| **Routing Inspector** | for each task: candidates, features, scores, strategy, sampled reliability, why one was chosen |
| **Context & Artifacts** | the run's stored outputs (versioned) and files; the report |
| **Observability** | events, LLM usage, telemetry |
| **Settings** | effective configuration (read-only): weights, model, telemetry, CORS |

Themes: Sand (default) and Charcoal; colours meet a 4.5:1 contrast ratio (accessibility).

---

## 13. Security

- **API keys**: set in `.env` as `EAOS_API_KEYS=name=key`. Stored and compared as **SHA-256 digests** (hashes), never in plain text, never in URLs or logs.
- Sent as `Authorization: Bearer <key>` or `X-API-Key`. WebSockets send it in the handshake protocol header, not the URL.
- **Throttling / lockout**: 10 failed attempts → locked out for 60 s (`RATE_LIMITED`).
- Placeholder/example keys are rejected (a bug found by a fresh-clone test).
- **Production guard**: refuses to start in production without keys.
- **Least privilege**: each agent may call only its permitted tools (`TOOL_NOT_PERMITTED` otherwise).
- Secrets are masked in Secret Scanner output.
- Not yet: user roles, SSO, TLS (future work).

---

## 14. Observability

- **Events**: every state change is stored in `execution_events` (the **audit log**) with a sequence number.
- **Live streaming**: WebSockets push events to the browser as they happen. The stream re-checks the last 500 sequence numbers so an event that committed late is never lost (D-34).
- **OpenTelemetry tracing**: spans for each run, task, attempt and LLM call (exporter: none, console or OTLP).
- **Structured logs**: text or JSON.
- **LLM usage**: every model call stored in `llm_usage` (purpose, model, tokens, latency, success).
- **Health**: `/health/live`, `/health/ready` (checks the database); agent health checks.

---

## 15. Evaluation and results

**Method.** A black-box harness (`evaluation/`) talks to the running system over HTTP like a real
client. Checks come from the data generator, never from the outputs.

| Measure | Result |
|---|---|
| Detection of planted problems (5 seeds) | **167 / 170** checks, **0 false positives** over 140 items |
| ... per area | access 100%, cost and capacity 100%, incident 100%, release 100%, delivery (DORA) 85% |
| Rule planner (24 objectives) | **24 / 24** exact (100%) |
| LLM planner | 83% produce a plan, **65%** exact |
| LLM-planned runs end to end | 5 of 6 runs, 21/21 checks |
| Fault cases | **5 / 5** fail visibly |
| Release run time | under 0.3 s |
| Routing study, 150 ms slower instance | runs on slow instance: greedy **100%**, Thompson **12%** |
| Routing study, instance breaks after run 20 | runs sent to broken instance: **7.2 → 4.3** per sequence |
| Failover | **100%** of runs succeeded in every routing case |
| Tests (on slides) | 233 backend + 36 frontend + 18 harness = **287**; now 296 after D-36 |
| Smoke test | **13 / 13** |
| Scenario live check | all 45 rule scenarios succeed; AI scenarios mostly succeed (one known limit, D-36) |

**Why the 3 delivery misses?** The random sample shows the planted effect weakly; an independent
recomputation confirmed the agent's numbers are right, so it is the data, not the agent.

**8 evaluation runs** showed exact LLM plans moving 52% → 65% as faults were fixed (D-30, D-31, the
prompt fix in run 7, D-34). Local model results vary by several points between runs.

---

## 16. The technology stack, one by one

| Technology | What it is | Why EAOS uses it |
|---|---|---|
| **Python 3.12** | programming language | backend, agents, analysis |
| **FastAPI** | Python web framework for APIs | fast, async, automatic validation and API docs |
| **asyncio** | Python's built-in concurrency (async/await) | run many tasks at once in one process |
| **Pydantic v2** | data validation with type hints | every contract, request and plan is validated |
| **pydantic-settings** | reads config from environment / `.env` | settings in one place, secrets out of code |
| **Uvicorn** | ASGI server that runs FastAPI | serves the API |
| **PostgreSQL 17** | relational database | durable storage, audit trail, percentile queries |
| **SQLAlchemy 2 (async)** | ORM: Python classes ↔ tables | type-safe queries without hand-written SQL |
| **asyncpg** | async PostgreSQL driver | fast DB access from asyncio |
| **Alembic** | database migration tool | versioned schema changes (`alembic upgrade head`) |
| **Ollama** | runs language models locally | no cloud, no cost, works offline |
| **qwen2.5:7b** | open 7-billion-parameter LLM from Alibaba | good JSON output for its size |
| **httpx** | HTTP client | the model gateway talks to Ollama/cloud |
| **React 18** | UI library (components) | the dashboard |
| **TypeScript (strict)** | JavaScript with types | catches mistakes before running |
| **Vite** | frontend build tool and dev server | fast builds; dev proxy to the API |
| **Tailwind CSS v4** | utility CSS classes | consistent styling and themes |
| **TanStack Query** | data fetching and caching for React | keeps screens in sync with the API |
| **React Flow** | graph drawing library | the task graph (DAG) view |
| **React Router** | page navigation | the 9 screens |
| **WebSockets** | two-way live connection | live event streaming |
| **OpenTelemetry (OTel)** | open standard for traces/metrics/logs | tracing runs, tasks, LLM calls |
| **Docker** | packages apps into containers | same environment everywhere |
| **Docker Compose** | runs several containers together | one command starts all |
| **nginx** | web server / reverse proxy | serves the dashboard, forwards `/api` |
| **pytest** | Python test framework | 239 backend tests |
| **Vitest + Testing Library** | JS test framework + UI testing | 39 frontend tests |
| **Git** | version control | history of every change |
| **python-pptx** | builds PowerPoint files | the final deck |

**Deliberately not used** (recorded): LangChain/LangGraph (a small gateway is enough and measures
every call), a vector database (context lives in PostgreSQL), cloud LLMs by default.

---

## 17. Computer science and AI terms

| Term | Meaning |
|---|---|
| **Agent** | a program that does one job autonomously given inputs; here, a specialised analysis worker |
| **Multi-agent system (MAS)** | many agents working together on one goal |
| **Orchestration** | coordinating many components: who does what, in what order, recovering from failure |
| **Control plane / data plane** | the deciding part vs the doing part |
| **Capability** | a named skill an agent declares (e.g. `secret_detection`); 61 in total |
| **Contract** | an agent's declared promise: capabilities, input/output schemas, tools, limits |
| **Registry** | the catalogue of agents and capabilities; discovery = finding agents by capability |
| **Instance / replica** | a running copy of an agent |
| **DAG** | directed acyclic graph: tasks with one-way dependencies and no loops |
| **Topological order** | an order that respects all dependencies |
| **Parallelism / concurrency** | doing several things at the same time / overlapping |
| **Idempotent** | doing it twice gives the same result |
| **Deterministic** | same input → same output every time (computed agents, rule planner) |
| **LLM** | large language model: predicts text; here qwen2.5 7B |
| **Parameters (7B)** | the learned weights of a model; 7 billion |
| **Token** | a piece of a word; models count input/output in tokens |
| **Prompt** | the text instructions given to a model |
| **Temperature** | randomness of model output; low (0-0.1) = more consistent |
| **Structured output / JSON schema** | forcing the model to answer in a defined JSON shape |
| **Hallucination** | the model stating something false with confidence |
| **Grounding** | tying model output to real facts; here, number checks and "only values from the objective/files" |
| **Repair loop** | send errors back to the model for one more try |
| **Fallback** | a safe alternative when the primary method fails (rule planner) |
| **RAG** | retrieval-augmented generation: fetch documents then generate; not used here |
| **Vector store / embeddings** | storing text as number vectors for similarity search; future work |
| **MCP** | Model Context Protocol: a standard way to give agents tools; future work |
| **A2A** | Agent-to-Agent protocol for agents to talk; in the literature |
| **Reinforcement learning (RL)** | learning by trial and reward; Phase 2 orchestration |
| **Multi-armed bandit** | choose among options with unknown payoff, balancing trying vs using; routing is one |
| **Thompson sampling** | bandit method: sample each option's success rate from its distribution, pick the best sample |
| **Exploration vs exploitation** | trying uncertain options vs using the best known |
| **Greedy** | always pick the current best estimate (never explores) |
| **Bayesian prior / posterior** | belief before data / updated belief after data |
| **Beta distribution** | distribution of a probability between 0 and 1; Beta(a, b) from successes and failures |
| **Failover** | switching to a backup when one fails |
| **Exponential backoff** | wait longer after each failure: 0.5 s, 1 s, 2 s ... |
| **Jitter** | random variation in wait times to avoid everyone retrying together |
| **Timeout** | maximum time allowed before giving up |
| **Fault injection / chaos testing** | breaking things on purpose to test recovery |
| **Graceful degradation** | still giving a partial, honest result when parts fail |
| **API** | application programming interface: how programs talk to the system |
| **REST** | style of HTTP API with resources and verbs (GET, POST, PUT, DELETE) |
| **Endpoint** | one API address, e.g. `POST /api/v1/runs` |
| **HTTP status codes** | 200 OK, 401 unauthorized, 404 not found, 422 invalid input, 429 too many requests, 500/502 server errors |
| **JSON** | text data format `{"key": "value"}` |
| **Schema** | the allowed shape of data |
| **ORM** | object-relational mapper (SQLAlchemy) |
| **Migration** | a versioned change to the database structure |
| **Transaction / commit** | a group of DB changes saved all-or-nothing |
| **Audit log** | permanent record of who/what happened, when |
| **Reverse proxy** | a server that forwards requests to another (nginx → API) |
| **Same-origin** | dashboard and API served from one address, so the browser allows calls |
| **CORS** | browser rule about calling another origin; configured allow-list |
| **Container / image** | packaged app / its template |
| **Environment variable / .env** | settings outside the code; secrets live here and are git-ignored |
| **Hash (SHA-256)** | one-way fingerprint of data; keys stored as hashes |
| **Rate limiting / throttling** | limiting attempts to stop abuse |
| **Least privilege** | give each part only the access it needs |
| **Latency** | time taken for one operation |
| **Throughput** | operations per unit of time |
| **p50 / p95** | median / 95th percentile: half are faster than p50; 95% are faster than p95 |
| **Unit / integration / end-to-end test** | tests one piece / pieces together / the whole system |
| **Smoke test** | a quick check that the deployed system basically works |
| **Regression test** | a test that makes sure a fixed bug stays fixed |
| **Type-check** | verifying types without running (`tsc`) |
| **ADR / decision record** | a short document of a design decision and its reasons (D-xx) |
| **Black-box testing** | testing only through the public interface |
| **Synthetic data / ground truth** | generated data / the known correct answers planted in it |

---

## 18. Software-company terms

### Site reliability (SRE) and incidents
| Term | Meaning |
|---|---|
| **SRE** | Site Reliability Engineering: keeping services reliable using engineering (Google's practice) |
| **SLI** | Service Level Indicator: a measured number, e.g. % of successful requests, or p95 latency |
| **SLO** | Service Level Objective: the target for an SLI, e.g. "99.9% of requests succeed over 30 days" |
| **SLA** | Service Level Agreement: a contract with customers, with penalties if broken (looser than the SLO) |
| **Availability** | share of time or requests that succeed; "three nines" = 99.9% |
| **Error budget** | the allowed failure: with a 99.9% SLO, 0.1% of requests may fail. Using it up means stop risky releases |
| **Burn rate** | how fast the error budget is being used; 1x = exactly on budget, 14.4x = would use a month's budget in about 2 days |
| **Multi-window alert** | alert only if the burn rate is high over both a long window (proves it is serious) and a short window (proves it is still happening): 1 h + 5 min, or 6 h + 30 min |
| **Incident** | an unplanned outage or degradation |
| **Outage** | service not available |
| **Onset** | when the incident started |
| **Root cause / RCA** | the underlying reason / root cause analysis |
| **MTTR** | mean time to restore (or recover) |
| **MTTD** | mean time to detect |
| **Postmortem** | written review after an incident: timeline, impact, cause, action items |
| **Blameless** | the postmortem focuses on systems and process, not blaming people |
| **Runbook / playbook** | step-by-step guide for handling known situations |
| **On-call** | the engineer responsible for responding to alerts now |
| **Pager / PagerDuty** | alerting that wakes the on-call engineer |
| **Telemetry** | data a system sends about itself: logs, metrics, traces |
| **Logs / metrics / traces** | text records / numeric time series / the path of one request through services |
| **Log level** | DEBUG, INFO, WARN, ERROR, FATAL |
| **Error burst** | a short period with many more errors than normal |
| **Latency SLO** | target for response time, e.g. 95% of requests under 300 ms |
| **Deploy / deployment** | putting a new version into production |
| **Rollback** | going back to the previous version |
| **Production (prod) / staging** | the live system for customers / a near-copy for testing |

### Release engineering and code
| Term | Meaning |
|---|---|
| **Release** | a version that is shipped to users |
| **Ship** | release to production |
| **Go / no-go** | the decision whether to release |
| **Quality gate** | a rule that must pass before release (no failing tests, no critical vulnerabilities...) |
| **CI/CD** | Continuous Integration (build and test every change) / Continuous Delivery or Deployment |
| **Pipeline** | the automated steps from code to production |
| **Commit** | a saved change in Git; has an author, message and changed files |
| **Branch / merge / PR** | a line of work / combining it / pull request (asking for review before merging) |
| **Code review** | another engineer checks a change |
| **Churn** | how many lines were added and deleted |
| **Hotspot** | a file that changes often and a lot: likely to contain bugs |
| **Knowledge concentration / bus factor** | how few people understand a file; bus factor 1 = one person knows it |
| **JUnit XML** | standard test-report file format |
| **Flaky test** | passes and fails on the same code; untrustworthy |
| **Test coverage** | how much code tests run |
| **Static analysis** | checking code without running it |
| **AST** | abstract syntax tree: the code's structure as a tree; used to measure complexity |
| **Cyclomatic complexity** | number of independent paths through a function (ifs, loops add 1); above 10 is hard to test |
| **Linting** | automatic style and bug checks |
| **Technical debt** | shortcuts that make future changes harder |
| **Dependency** | a third-party library your code uses |
| **requirements.txt / package.json** | lists of Python / JavaScript dependencies |
| **Pinned version** | an exact version (`==2.1.0`); unpinned (`>=2`) can change without warning |
| **Supply-chain security** | risks from the libraries you depend on |
| **Vulnerability / CVE** | a security flaw / Common Vulnerabilities and Exposures, its public ID |
| **Advisory / OSV** | a published notice about a vulnerability / Open Source Vulnerabilities format |
| **Severity (CVSS)** | how bad: critical, high, medium, low |
| **Secret / credential leak** | a password, key or token committed into code or config |
| **Token / JWT** | an access credential / JSON Web Token, a signed token format |
| **Entropy** | randomness of a string; random-looking strings may be keys |
| **API contract** | the promised shape of an API |
| **OpenAPI** | standard JSON/YAML description of a REST API |
| **Breaking change** | a change that breaks existing clients (removed endpoint, new required field) |
| **Semver** | semantic versioning MAJOR.MINOR.PATCH: breaking → major, new feature → minor, fix → patch. 1.4.0 → 1.5.0 is minor, so breaking changes are not allowed |
| **Backward compatible** | old clients still work |
| **Hotfix** | an urgent small fix released quickly |
| **Change risk** | how likely a change is to cause problems |

### Delivery performance
| Term | Meaning |
|---|---|
| **DORA** | DevOps Research and Assessment (Google's research group); its 4 key metrics measure delivery |
| **Deployment frequency** | how often you deploy to production |
| **Lead time for changes** | time from commit to running in production |
| **Change failure rate** | % of deployments that cause a failure |
| **Time to restore service** | how long to recover from a failure (MTTR) |
| **Elite / High / Medium / Low** | DORA performance bands |
| **DevOps** | development and operations working as one, with automation |
| **Accelerate** | the book (Forsgren, Humble, Kim) that defined DORA metrics |

### Cloud cost and capacity
| Term | Meaning |
|---|---|
| **FinOps** | financial operations for cloud: making teams accountable for cloud spend |
| **Billing export** | the cloud provider's detailed cost file |
| **Cost driver** | what causes most of the cost |
| **Cost allocation / tagging** | labelling resources by team or project; untagged cost cannot be charged to anyone |
| **Idle resource** | paid for but not used |
| **Cost anomaly** | an unusual spike in spending |
| **Capacity planning** | predicting when resources (CPU, disk, memory) will run out |
| **Utilisation** | % of a resource in use |
| **Threshold** | the level that triggers action (85% here) |
| **Right-sizing** | matching resource size to real usage |
| **AWS / Azure / GCP** | the three big cloud providers |
| **Opex / Capex** | operating vs capital expenditure |
| **Budget / forecast** | planned spend / predicted spend |

### Security and compliance
| Term | Meaning |
|---|---|
| **IAM** | Identity and Access Management: who has which accounts and permissions |
| **Access review** | a periodic check that everyone has only the access they need |
| **Least privilege** | give only the minimum access needed |
| **MFA / 2FA** | multi-factor / two-factor authentication (password + phone code) |
| **Privileged account** | admin or root-level access |
| **Dormant account** | not used for a long time (e.g. 90 days) |
| **Leaver / joiner / mover** | employee leaving / joining / changing role; leavers must lose access |
| **Separation of duties (SoD)** | no single person should hold two conflicting powers (e.g. create and approve payments) |
| **Service account** | an account used by software, not a person |
| **SSO** | single sign-on: one login for many systems |
| **RBAC** | role-based access control |
| **SOC 2** | US audit standard for how a company protects customer data; access reviews are evidence |
| **ISO 27001** | international standard for information security management |
| **GDPR** | EU data-privacy law |
| **Audit / evidence** | an independent check / the records that prove a control works |
| **Compliance** | following required rules and standards |
| **TLS / HTTPS** | encryption of network traffic |
| **Zero trust** | never trust by default, always verify |

### Business and team terms
| Term | Meaning |
|---|---|
| **Enterprise** | a large organisation |
| **Stakeholder** | anyone affected by the work (manager, customer, auditor) |
| **KPI** | key performance indicator |
| **OKR** | objectives and key results (goal setting) |
| **ROI** | return on investment |
| **POC / MVP** | proof of concept / minimum viable product |
| **Roadmap** | planned future work |
| **Backlog** | list of work not yet done |
| **Sprint / Agile / Scrum** | short work cycle / flexible iterative development / one Agile method |
| **Stand-up** | short daily team meeting |
| **SaaS** | software as a service (cloud apps) |
| **Vendor lock-in** | being stuck with one provider; EAOS's local model avoids it |
| **Scalability** | handling more load by adding resources |
| **Observability** | being able to understand a system from its outputs |
| **Governance** | rules and oversight over how systems (and AI) are used |
| **Human in the loop** | a person approves or checks AI actions (future approval gates) |

---

## 19. Statistics terms used by the agents

| Term | Meaning |
|---|---|
| **Mean / median** | average / middle value (median ignores extreme values) |
| **Standard deviation (σ)** | how spread out values are |
| **z-score** | how many standard deviations a value is from the mean; abs(z) of 3 or more = outlier here |
| **IQR** | interquartile range: Q3 − Q1 (the middle 50%); outlier if below Q1 − 1.5×IQR or above Q3 + 1.5×IQR |
| **Quartiles (Q1, Q3)** | the 25% and 75% points |
| **MAD** | median absolute deviation: a spread measure robust to outliers |
| **Modified z-score** | 0.6745 × (x − median) / MAD; outlier if above 3.5 (Iglewicz and Hoaglin). Used by Verification |
| **Robust statistic** | not easily thrown off by extreme values |
| **Outlier / anomaly** | a value far from the rest |
| **Pearson correlation (r)** | how strongly two columns move together, −1 to +1 |
| **Correlation vs causation** | moving together does not prove one causes the other (hence "correlation, not proof") |
| **Linear regression / least squares** | fitting a straight line by minimising squared errors (Capacity Planner) |
| **R²** | how well the line fits, 0 to 1 |
| **Residuals** | differences between the data and the fitted line |
| **95% interval / band** | the range the true value probably lies in |
| **Percentile (p50, p90, p95)** | value below which that % of observations fall |
| **False positive / false negative** | flagged but not a problem / a problem that was missed |
| **Precision / recall** | of what was flagged, how much was right / of real problems, how many were found (planner evaluation) |
| **Seed** | starting number for randomness; same seed = repeatable data |
| **Prior** | assumption before data (Beta(2,2) = "about 50%, weakly held") |

---

## 20. Everyday abbreviations

| Abbreviation | Meaning |
|---|---|
| **TL;DR** | "too long; didn't read": a very short summary at the top |
| **FYI** | for your information |
| **ETA** | estimated time of arrival / completion |
| **EOD** | end of day |
| **ASAP** | as soon as possible |
| **WIP** | work in progress |
| **PR** | pull request |
| **LGTM** | "looks good to me" (code review approval) |
| **N/A** | not applicable |
| **TBD / TBA** | to be decided / announced |
| **e.g. / i.e.** | for example / that is |
| **vs** | versus |
| **PoC** | proof of concept |
| **QA** | quality assurance (testing) |
| **UI / UX** | user interface / user experience |
| **DB** | database |
| **CSV** | comma-separated values (spreadsheet as text) |
| **XML / JSON / YAML** | text data formats |
| **ID / UUID** | identifier / universally unique identifier |
| **ms / s** | milliseconds / seconds |
| **KB / MB** | kilobytes / megabytes |
| **GPU / CPU** | graphics / central processor |
| **OSS** | open-source software |
| **SDK** | software development kit |
| **CLI** | command-line interface |
| **IDE** | integrated development environment (VS Code) |

---

## 21. EAOS's own vocabulary

| Term | Meaning in EAOS |
|---|---|
| **Objective** | what the user wants, in plain words |
| **Plan / PlanSpec / TaskSpec** | the task list / its data type / one task's definition |
| **Planner used** | rule or llm; `fallback_reason` explains a fallback |
| **Corrections** | automatic fixes to an AI plan, shown to the user |
| **Warnings** | tasks that will fail as planned (shown before running) |
| **Run / task / attempt** | one execution of a plan / one step / one try of a step |
| **Findings** | an agent's computed result object |
| **Summary** | an agent's one-line result |
| **findings_kind** | computed / model_generated / mixed |
| **Artifact** | an input file of a run |
| **Dataset** | the CSV for the data-analysis workflow |
| **Context entry** | a stored, versioned output in a run |
| **InputRef** | `{"ref": "task.findings"}`: passing one task's output to another |
| **x-eaos-artifact** | marks an input that takes a file name |
| **x-eaos-from** | marks an input that takes findings from a certain capability |
| **Tool Fabric** | the gatekeeper for tool calls |
| **Model gateway** | the gatekeeper for model calls; logs to `llm_usage` |
| **Selection decision** | the stored record of a routing choice |
| **Strategy** | thompson (default) or greedy |
| **Instance** | `<agent-key>` or `<agent-key>-2` |
| **Fault** | injected failure rate and/or added latency, labelled simulated |
| **Ground truth** | the planted problems in sample data |
| **Scenario** | one of 50 ready-made objective + data combinations |
| **Bundle** | a folder of sample files for one workflow |
| **Unverified numbers** | numbers in AI text that are not in the facts |
| **D-xx** | decision record number in `docs/decisions.md` (D-01 to D-36) |
| **Smoke test** | `scripts/smoke_test.py`, 13 checks on the running stack |
| **Harness** | `evaluation/`, the measurement program |

**Key decision records to remember:** D-13 selection learns from history; D-23 themes and contrast;
D-28 API-key authentication; D-30 corrections to AI plans; D-31 file inputs only take real files;
D-32 instances, Thompson sampling, failover, fault injection; D-33 readable results and run
explanations; D-34 declared producers and the stream fix; D-35 explanations on every page; D-36
50 scenarios and typed requests.

---

## 22. Likely viva questions with answers

**What is EAOS in one sentence?**
A control plane and runtime that plans, routes, runs and explains workflows made of many specialised agents, with computed results kept separate from AI-written text.

**Is it really "AI agents" if 20 of 24 are rule-based?**
They are autonomous workers with contracts and capabilities, which is what an agent is in orchestration. We use AI where it adds value (planning from plain language, narratives, explanations) and computation where answers must be exact and repeatable. A release gate must give the same, provable answer every time. Our evaluation shows why: the LLM planner is 65% exact, the rule planner 100%.

**What happens if the LLM produces a wrong plan?**
Automatic corrections, then the compiler checks it; issues go back once for repair; if still wrong, the rule planner takes over and the reason is recorded. A bad plan cannot run.

**Why Thompson sampling and not just picking the best?**
Picking the best (greedy) never tries alternatives, so it cannot discover that another instance became better. In our study greedy stayed on a 150 ms slower instance in 100% of runs; Thompson in 12%. Thompson explores in proportion to uncertainty.

**Why is copy B almost never chosen?**
Copy A has a long perfect record, so its sampled reliability is almost always high; B is chosen only when its uncertain sample happens to be higher. If A starts failing, B takes over automatically (shown with fault injection).

**What is the difference between retry and failover?**
Retry waits (exponential backoff with jitter) and tries again; failover retries immediately on the other instance.

**What happens when a task fails?**
Its dependents become BLOCKED, never marked successful. The run ends PARTIALLY_SUCCEEDED or FAILED, and the gate reports what it could not evaluate.

**How do you stop the AI from making up numbers?**
Every number in AI text is checked against the computed facts; unknown numbers are listed as unverified. AI text sits beside the computed result and never replaces it, and the AI may not assign severity.

**Why a local model?**
Works offline, no cost, no data leaves the machine, no vendor lock-in. A cloud model can be configured.

**Why not LangChain?**
We needed only a small gateway; building it ourselves lets us log and measure every call and keep the code simple. The reason is recorded.

**How do agents share information?**
Through a run-scoped, versioned context in PostgreSQL. A task gets another's output only through a declared input reference, never by searching.

**How is it secure?**
Hashed API keys, never in URLs or logs, lockout after repeated failures, a production guard, and least privilege for tools. Roles, SSO and TLS are future work.

**How did you evaluate accuracy without real company data?**
Synthetic data with planted problems (ground truth). A black-box harness runs against the live system over HTTP, over 5 random seeds. Result: 167/170 checks, 0 false positives.

**Why did delivery score 85%?**
The random sample shows the planted effect weakly; an independent recomputation confirms the agent's numbers are correct.

**What are the limitations?**
Synthetic data; single process (restart fails in-flight runs); 7B planner at 65% exact; routing samples reliability but not latency; no roles/SSO/TLS; the AI planner can sometimes add a dataset step when there is no dataset (D-36).

**What is Phase 2?**
RL-based orchestration on recorded decisions, distributed workers and resumable runs, human approval gates and a policy engine, MCP tools and remote agents, persistent memory, roles/SSO, cost budgets and load testing.

**What does "explain in plain language" use?**
The local model, given only the page's or run's own figures, writes for a non-engineer; numbers are checked; labelled AI-written.

**How does the typed request work?**
The model sees the 50-scenario list and the user's words, returns one scenario id or none plus a rewritten objective. Invented ids are discarded; the plan is still validated.

**How many tests, and what kinds?**
Backend 239 (on real PostgreSQL), frontend 39, harness 18, plus the 13-check smoke test and the live scenario check. Slides show 287 from before the last change.

**What is a DAG and why acyclic?**
A graph of tasks with one-way dependencies and no loops, so there is always a valid order and no task waits forever.

**What is an SLO and an error budget?** (and other domain terms)
See section 18. Example: SLO 99.9% success; the error budget is 0.1% failures; burn rate 14.4x means the monthly budget would be gone in about 2 days.

---

## 23. Numbers cheat sheet

- 24 agents, 48 instances (2 each), 61 capabilities, 7 workflows, 50 scenarios, 9 screens, 13 tables, 36 decision records
- 4 agents use AI; 20 are computed
- Weights: capability 0.40, reliability 0.25, availability 0.15, performance 0.20
- Reliability = (successes + 2) / (attempts + 4) over the last 50 attempts; Beta(2,2) prior
- Retries: 3 attempts, backoff from 0.5 s doubling, with jitter; timeout 60 s; max parallel 4 by default
- Lockout: 10 failed key attempts → 60 s
- Ports: web 8080, API 8001, Postgres 5433, Ollama 11434; dev: API 8000, Vite 5173
- Model: qwen2.5:7b on Ollama
- Detection 167/170, 0 false positives (140 items), faults 5/5, rule planner 24/24, LLM planner 83% produced / 65% exact
- Routing: slow instance 100% (greedy) vs 12% (Thompson); broken instance 7.2 → 4.3 runs; failover 100% success
- Release sample: 2 failing + 1 flaky test, 1 critical + 1 high vulnerability, 3 secrets, complexity 15 > 10, 3 breaking API changes, 1.4.0 → 1.5.0 minor bump, NO-GO, under 0.3 s
- Incident sample: top cause D-1043, 2 minutes before the error burst
- SLO alerts: fast burn 14.4x over 1 h and 5 min; slow burn 6x over 6 h and 30 min; breached at 100% budget used, at risk at 50%
- Anomaly: abs(z) of 3 or more, IQR 1.5×; verification modified z above 3.5; risk bands: 10 or more critical, 6 or more high, 3.5 or more medium
- Capacity threshold 85%; code complexity limit 10; function length 60 lines
- Tests: 239 backend + 39 frontend + 18 harness (slides: 233 + 36 + 18 = 287); smoke 13/13
