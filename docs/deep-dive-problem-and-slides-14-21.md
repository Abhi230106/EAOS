# Deep dive: the problem statement and slides 14-21

Everything here is taken from the code and the committed results. Each part has:
the idea, how EAOS does it (with real formulas and defaults), related topics you may be asked about,
a short worked example, and lines you can say.

---

## Part A. The problem statement and project introduction

### A1. What is an "AI agent"?
An **agent** is a program that is given a goal and some inputs, decides what to do, uses tools, and
returns a result, without a person guiding each step.

Two kinds exist in practice:
| Kind | How it decides | Strength | Weakness |
|---|---|---|---|
| **LLM agent** | A language model reads the situation and writes the next step | Handles new wording and fuzzy tasks | Can be wrong or make things up (hallucinate) |
| **Computed (deterministic) agent** | Fixed code and rules | Exact, repeatable, provable | Only does what it was programmed for |

EAOS uses both, on purpose: 20 computed agents for checks that must be provable, 4 AI agents for
writing, plus AI for planning and explanations.

### A2. Why companies end up with many agents
Specialisation works better than one "do everything" bot. A modern software company has separate
jobs: watch production (SRE), decide releases, track delivery speed, control cloud costs, prove
security compliance. Each team builds or buys an agent for its own job.

### A3. What goes wrong: the seven pains
| # | Pain | What it looks like in a company | How EAOS answers it |
|---|---|---|---|
| 1 | **Isolation** | Each agent has its own hand-written glue code; nothing is shared | One registry and one runtime for all agents |
| 2 | **No discovery** | To use an agent you must know its name and API | **Capabilities**: a task asks for a skill ("secret_detection") and EAOS finds who has it |
| 3 | **Static workflows** | Workflows are hard-coded; a new request means new code | **Planner** builds the workflow from a sentence (rules or validated AI) |
| 4 | **No communication / memory** | One agent's result is copied by hand into the next | **Shared run context**: outputs stored and passed through declared inputs |
| 5 | **No monitoring** | Nobody knows what ran, when, or why it failed | Live **event stream**, audit log, routing decisions, model usage |
| 6 | **No lifecycle / resilience** | A failing agent is noticed days later; no backup | Health checks, **2 instances per agent**, reliability tracking, **failover** |
| 7 | **No trust in AI output** | AI plans or reports may be wrong and look confident | AI plans are **validated**; AI text is **labelled** and its **numbers checked** |

### A4. The formal problem statement
> "There is no unified platform for centralised orchestration, coordination, monitoring and lifecycle
> management of multiple specialised enterprise AI agents."

**Objectives that follow from it:**
1. Register agents with declared contracts and capabilities, and discover them by capability.
2. Turn an objective into a validated task graph.
3. Route each task to the best agent instance and learn from outcomes.
4. Execute in parallel with timeouts, retries, failover and honest failure.
5. Share results between agents in a controlled way.
6. Record and stream everything; explain results in plain language with clear provenance.
7. Measure all of this against known ground truth.

**Scope:** software-engineering operations (incidents, releases, delivery, cost and capacity, access
compliance, data analysis, documents). **Out of scope for Phase 1:** distributed workers, real-company
data, user roles/SSO, RL-based orchestration (Phase 2).

### A5. Related topics you may be asked about
- **Orchestration vs choreography.** Orchestration = one central coordinator tells each worker what to do (EAOS). Choreography = workers react to each other's events with no centre. Orchestration is easier to monitor, audit and control, which enterprises need.
- **Control plane vs data plane.** Control plane decides (plan, route, policy); data plane does the work (agents). Same idea as networking and Kubernetes.
- **Analogy: Kubernetes.** Kubernetes manages containers: it schedules them, checks health, restarts failures, keeps records. EAOS does the equivalent for agents: schedules tasks to agent instances, tracks reliability, fails over, keeps an audit log.
- **Why "enterprise".** Enterprises need audit trails, compliance evidence (SOC 2, ISO 27001), security (least privilege, keys), privacy (data stays inside: local model), and explainability (why a decision was made).
- **Agent lifecycle.** Register → health-check → online / degraded / offline / disabled → measured over time → replaced or disabled.
- **Multi-agent system (MAS).** Many agents working toward one goal; the coordination problem is central in the literature (Sun et al.).

### A6. The 2 a.m. story (use it to open)
Payments go down at 2 a.m. The company has agents for logs, error rates, deployments and reports, but
they are islands: the log agent sees the error flood, the monitoring agent sees the target broken,
the deployment agent knows a change went out two minutes earlier, and nobody connects them. One agent
has been silently failing for three days. An engineer stitches it together by hand.

With EAOS: one sentence ("Payments went down. Figure out why and write it up."), a validated plan
(logs and SLO in parallel → change correlation → postmortem), agents chosen by reliability, failover if
one breaks, shared results, and in seconds: deploy **D-1043**, two minutes before onset on the same
service, is the top candidate, with a postmortem whose AI summary is number-checked.

**One-line intro:** "EAOS turns a crowd of isolated agents into a team that plans, works together,
recovers from failure, and explains itself, and we measured every part of it."

---

## Part B. Slide 14: Routing that learns

### B1. The idea
After planning, every task needs a worker. Every agent runs as **2 instances** (e.g.
`agent-test-reliability` and `agent-test-reliability-2`), like two replicas of a service. Routing =
choosing which instance runs each task. Choosing well means: the right skill, healthy, not overloaded,
fast, and with a good track record.

**Why two instances?** Redundancy (if one fails, the other takes over) and choice (the system can learn
which is better). Same code, but separate records: own concurrency slots, health, attempt history.
Differences arise from what actually happens to them (load, faults).

### B2. Stage 1: eligibility (hard filter)
An instance is eligible only if it:
1. declares **every** capability the task requires,
2. is **enabled**,
3. is **not OFFLINE**,
4. has its implementation loaded in this process,
5. (during retries) **has not already failed this task**, so a retry goes somewhere new.

Rejected instances are listed with the reason. If none is eligible, the task fails with
`NO_ELIGIBLE_AGENT`; it is **never** sent to an unrelated agent.

### B3. Stage 2: ranking (weighted score)
`score = 0.40 x capability + 0.25 x reliability + 0.15 x availability + 0.20 x performance`
Each feature is a number between 0 and 1:

| Feature | Exact formula in the code | Meaning |
|---|---|---|
| **capability** | required capabilities / declared capabilities | A specialist built for exactly this job beats a generalist that also has it |
| **reliability** | Beta-prior success rate over the last 50 attempts (sampled under Thompson) | Track record |
| **availability** | 1 - in_flight / max_concurrency, **halved if DEGRADED** | Free capacity right now |
| **performance** | ref / (ref + p50), ref = median p50 latency of the candidates with history; 0.5 if no history | Faster than the group scores above 0.5, slower below |

Ties are broken by lower `cost_hint`, then by name. The weights can be overridden per run in the
Workflow Builder (they must add up to 1.00). This is a form of **multi-criteria decision making**
(weighted sum model).

### B4. Reliability, and why "+2 / +4"
`reliability = (successes + 2) / (attempts + 4)` over the last 50 attempts.

This is the mean of a **Beta(successes + 2, failures + 2)** distribution, i.e. we start from a
**Beta(2, 2) prior**:
- A brand-new instance (0 attempts) gets (0 + 2) / (0 + 4) = **0.5**: "unknown, assume average".
- One failure cannot drop an instance to 0, one success cannot lift it to 1: small samples are damped.
- With lots of data the prior stops mattering: 50/50 gives 52/54 = **0.963**.

**The window of 50** makes the system adapt: old behaviour is forgotten, so an instance that breaks
(or is fixed) changes its score within a few dozen attempts.

### B5. Related topic: the multi-armed bandit problem
Imagine slot machines ("one-armed bandits") with unknown payout rates. Each pull either uses the
machine you believe is best (**exploitation**) or tries another to learn more (**exploration**).
Choosing an agent instance is exactly this problem: each instance is an arm, success is the reward.

| Strategy | How it chooses | Problem |
|---|---|---|
| **Greedy** | Always the best average so far | Never explores, so it can stay stuck on a worse option forever |
| **Epsilon-greedy** | Greedy, but a fixed % of the time picks randomly | Explores blindly, even when it is already sure |
| **UCB** (upper confidence bound) | Adds a bonus for uncertainty | Good, but needs tuning of the bonus |
| **Thompson sampling** (EAOS) | Draw a random plausible success rate for each option from its Beta posterior; pick the highest draw | Explores **in proportion to uncertainty**, no tuning, simple |

### B6. Thompson sampling in EAOS, step by step
For each eligible instance:
1. Look up successes and failures in its last 50 attempts.
2. Draw one random number from **Beta(successes + 2, failures + 2)**.
3. Use that number as the reliability feature in the score.
4. Highest total score wins.

**Worked example.**
- Copy A: 50 successes, 0 failures -> Beta(52, 2). Draws almost always 0.93-0.99.
- Copy B: 3 successes, 0 failures -> Beta(5, 2). Draws spread widely, roughly 0.4-0.98.
- Most of the time A draws higher, so A is chosen; occasionally B draws very high and is tried.
- If A starts failing (say 30 successes, 20 failures -> Beta(32, 22), around 0.6), B's draws now win
  most of the time and traffic moves to B **automatically**.

Both the **posterior mean** and the **sampled value** are stored in every decision, so the choice can be
audited (Routing Inspector). Tests that need a fixed answer use `greedy`.

### B7. Failover
If an attempt fails with a **retryable** error and another eligible instance has not failed this task,
the retry goes there **immediately** (no backoff wait). It is recorded as a new selection decision and
an `AGENT_SELECTED` event with `failover: true`.

### B8. Related topics
- **Bayesian statistics:** prior (belief before data), likelihood (data), posterior (updated belief). Beta is the "conjugate prior" for success/failure data, so updating is just adding counts.
- **Load balancing** (round-robin, least-connections) spreads load but does not learn quality; EAOS's availability feature covers load, reliability covers quality.
- **Reinforcement learning:** bandits are the simplest RL problem (no state). Phase 2 extends this to full RL orchestration using the stored decisions as data.
- **Limitation:** only reliability is sampled; latency uses the median. So in 1 of 10 study repetitions Thompson stayed on a slower instance. Fix: sample latency too, or a contextual bandit.

### B9. Lines to say
"Routing has a hard filter and a learned ranking. The ranking blends skill fit, track record, free
capacity and speed; the track record is sampled from a Beta distribution, which is Thompson sampling.
Uncertain instances get tried occasionally, reliable ones win, and if an attempt fails we fail over to
the other instance at once."

---

## Part C. Slide 15: Execution runtime and fault tolerance

### C1. The task graph (DAG)
A plan is a **directed acyclic graph**: tasks are nodes, "depends on" is an arrow, and there are no
loops (the compiler rejects cycles). Without loops there is always a valid order (**topological
order**), and no task can wait forever.

### C2. Running in parallel
- A task becomes **READY** when all its dependencies have **SUCCEEDED**.
- READY tasks start as long as there is room: the run's **max parallel** limit (default 4 in the
  builder) and the chosen instance's own **concurrency slots** (`max_concurrency`).
- It is built on **asyncio**: one Python process runs many tasks concurrently by switching between them
  while they wait; heavy calculations run in worker threads so the system stays responsive.

### C3. The task state machine
| State | Meaning | Can go to |
|---|---|---|
| PENDING | Waiting for dependencies | READY, BLOCKED, CANCELLED |
| READY | Dependencies done, waiting for a slot | RUNNING, FAILED, CANCELLED |
| RUNNING | An attempt is executing | SUCCEEDED, FAILED, TIMED_OUT, RETRYING, CANCELLED |
| RETRYING | Waiting for the backoff before the next attempt | RUNNING, FAILED, CANCELLED |
| SUCCEEDED / FAILED / TIMED_OUT / CANCELLED / BLOCKED | Final | nothing |

Any other change is refused (`INVALID_STATE_TRANSITION`). This is a **finite state machine**: it makes
impossible situations (e.g. "succeeded then running again") impossible in code.

### C4. One attempt, in detail
1. Inputs are resolved (values, file names, or `{"ref": "task.findings"}` from shared context).
2. The agent runs with a **timeout** (default **60 s**).
3. Tool calls are checked against `permitted_tools`.
4. The result is **validated against the agent's output schema** (`OUTPUT_VALIDATION_FAILED` otherwise).
5. The attempt (agent, start, duration, state, error) is saved in `task_attempts`.

### C5. Errors: retry or not?
| Retryable (temporary) | Not retryable (would fail again) |
|---|---|
| `TIMEOUT`, `AGENT_ERROR`, `PROVIDER_UNAVAILABLE` (model down) | `INVALID_INPUT`, `OUTPUT_VALIDATION_FAILED`, `TOOL_NOT_PERMITTED`, `NO_ELIGIBLE_AGENT`, `INVALID_PLAN` |

### C6. Retries: exponential backoff with jitter
Defaults per agent: **3 attempts**, base delay **0.5 s**, doubling each time (0.5 s, 1 s, 2 s ... up to
a maximum), with **jitter** (a random spread).
- **Why exponential:** a struggling service gets more breathing room each time.
- **Why jitter:** if many tasks fail at once and all retry at exactly the same moment, they hit the
  service together again (the **thundering herd** problem). Randomness spreads them out.
- **Retry vs failover:** retry waits and tries again; failover tries the other instance immediately.

### C7. Honest failure
- If a **required** task fails, every task that depends on it becomes **BLOCKED** with
  `DEPENDENCY_FAILED`. It never ran, and it is never shown as succeeded.
- **Optional** tasks (e.g. the six checks feeding the release gate) let the aggregator still run. The
  gate marks a check it has no evidence for as **not evaluated**, never as passed.
- **Run result:** SUCCEEDED (all good), PARTIALLY_SUCCEEDED (finished, some tasks not), FAILED, CANCELLED.
- **Cancel:** the user can cancel; running tasks stop, the rest become CANCELLED.

### C8. Related topics
- **Fault tolerance:** keep working correctly when parts fail (retries, failover, isolation of failures).
- **Graceful degradation:** a partial but honest result (GO-WITH-RISKS with "not evaluated" gates) instead of a crash or a fake pass.
- **Idempotency:** a retry should be safe to repeat; EAOS agents only read inputs and compute, so repeating is safe.
- **Durable execution (Temporal):** runs survive a crash and resume. EAOS does not yet: a restart fails in-progress runs (stated limitation, Phase 2).
- **Fail fast vs retry:** bad input fails fast; temporary faults are retried.

### C9. Lines to say
"Independent tasks run at the same time within limits. Every attempt is timed out and its output
validated. Temporary errors are retried with exponential backoff and jitter or failed over to the
other instance; bad input fails immediately. If a required step fails, everything after it is
BLOCKED, never faked."

---

## Part D. Slide 16: Explainability and provenance

### D1. Provenance
**Provenance** (also *data lineage*) = where a piece of information came from. Every output in EAOS has
`findings_kind`:
| Value | Source | Shown as |
|---|---|---|
| `computed` | Deterministic code over the real files | accent colour, "computed" |
| `model_generated` | Written by the language model | purple, "AI-written" |
| `mixed` | Both, in **separate fields** (e.g. postmortem: computed timeline + AI summary) | "computed + model" |

### D2. Why it matters: hallucination and trust
**Hallucination** = a model stating something false with confidence. In operations, a wrong number in a
report can cause a wrong decision. So EAOS never lets AI text become the fact: the computed result is
the source of truth, AI text sits beside it.

### D3. The number check
1. Collect every number in the facts given to the model (including numbers inside figure names, like
   "last 24 hours").
2. Extract every number in the AI's text.
3. Any number in the text that is not among the facts is listed in `unverified_numbers`.
- **Limit:** it catches invented numbers, not a wrong sentence built from real numbers (e.g. "2 critical"
  when there was 1 critical and 1 high). The computed line beside it stays authoritative.

### D4. Other safeguards on AI output
- The model only sees computed facts and is told not to add facts.
- Output must match a JSON schema; invented task names are dropped; invented scenario IDs are dropped.
- **No AI severity:** an early version let the AI label steps good/attention/problem; it labelled a
  critical vulnerability "good". Now the status shown is always the computed task state.
- Every model call is logged in `llm_usage` (purpose, model, tokens, latency).

### D5. Where explanations appear
| Feature | Endpoint | Stored? |
|---|---|---|
| Explain this run | `POST /api/v1/runs/{id}/explanation` | Yes, context entry `_explanation`, versioned |
| Explain any page (Overview, Agents, Plan, Routing, Context, Observability) | `POST /api/v1/explain` | No (figures change) |
| Understand a typed request | `POST /api/v1/scenarios/interpret` | No |

### D6. Related topics
- **Explainable AI (XAI):** making AI behaviour understandable to people.
- **Grounding:** tying model output to real data (here: facts in, numbers checked).
- **Human-in-the-loop:** people read and decide; AI supports, does not replace.
- **Auditability:** anyone can trace a statement back to the computed finding and its method.

### D7. Lines to say
"Every output is labelled computed or AI-written. Facts come from code; AI only writes around them,
its numbers are checked, and it is not allowed to judge severity."

---

## Part E. Slide 17: Software and tools

| Technology | What it is | Why we chose it / role in EAOS |
|---|---|---|
| **Python 3.12** | Programming language | Backend, agents, tools; rich data libraries |
| **FastAPI** | Async web framework | API endpoints, validation, auto API docs (`/docs`) |
| **asyncio** | Python concurrency | Many tasks in parallel in one process |
| **Pydantic v2** | Data validation from type hints | Every contract, plan, request and AI output validated |
| **PostgreSQL 17** | Relational database (ACID transactions) | Durable records, audit trail, percentile queries for p50/p95 |
| **SQLAlchemy 2 (async)** | ORM | Tables as Python classes, safe queries |
| **Alembic** | Migrations | Versioned schema changes; drift check |
| **Ollama + qwen2.5:7b** | Local model runner + 7-billion-parameter open model | Offline, free, private; good JSON output for its size |
| **OpenAI-compatible API (optional)** | Standard API many providers support | Plug in a cloud model without code changes |
| **httpx** | HTTP client | The model gateway talks to Ollama/cloud |
| **React 18 + TypeScript** | UI library + typed JavaScript | Dashboard; types catch mistakes at build time |
| **Vite** | Build tool / dev server | Fast builds, proxy to API in development |
| **Tailwind CSS v4** | Utility CSS | Consistent design, two themes, contrast-checked |
| **React Flow** | Graph drawing | Task graph (DAG) views |
| **TanStack Query** | Data fetching and caching | Screens stay in sync with the API |
| **WebSockets** | Live two-way connection | Events streamed as they happen (no refreshing) |
| **OpenTelemetry** | Open tracing standard | Spans for runs, tasks, attempts and model calls |
| **API keys (SHA-256)** | Hashed credentials | Keys never stored in plain text, never in URLs or logs |
| **Docker + Compose** | Containers | One command starts postgres, api, web |
| **nginx** | Web server / reverse proxy | Serves the dashboard, forwards `/api` and WebSockets |
| **pytest / Vitest + Testing Library** | Test frameworks | Backend on a real database; frontend components |
| **Evaluation harness** | Our own black-box tester | Measures accuracy against planted ground truth |
| **Git, VS Code, Claude Code** | Version control, editor, AI coding assistant | Development |

**Changes from the proposal (recorded with reasons):**
- **No LangChain/LangGraph:** a small gateway was enough and lets every model call be logged and measured.
- **No vector database:** run memory is structured data in PostgreSQL; long-term semantic memory is Phase 2.
- **Local model by default:** offline, no cost, no data leaves the machine, no vendor lock-in.

**Related topics:** REST vs WebSocket (request/response vs push); async vs threads; ACID (atomic,
consistent, isolated, durable); ORM vs raw SQL; containers vs virtual machines (containers share the OS
kernel, lighter); reverse proxy and same-origin (browser security).

---

## Part F. Slide 18: Planning a workflow (Workflow Builder)

### F1. The screen, field by field
| Field | What it does |
|---|---|
| **Scenario** | 50 ready-made scenarios in 8 groups; loads objective, files, dataset, planner |
| **...or describe what you need + Understand with AI** | The model picks one of the 50 scenarios (or none) and rewrites your request; invented IDs are discarded; planner set to auto |
| **Planted ground truth** | The problems hidden in the sample files (for checking) |
| **Objective** | The goal in words; editable |
| **Input files** | Up to 10 files, 5 MB each (logs, CSV, XML, JSON, Python...) |
| **Dataset CSV** | For the data-analysis workflow |
| **Planner** | rule / auto (AI, validated, falls back) / llm only |
| **Max parallel tasks** | Upper limit on simultaneous tasks |
| **Override routing weights** | Change the 0.40/0.25/0.15/0.20 weights for this run (sum must be 1.00) |
| **Preview plan** | Builds and validates the plan; **runs nothing** |

### F2. What the preview shows
- The **task graph**; **planner used** (and the model name for AI plans); number of tasks.
- **Fallback reason** if the AI plan was rejected and rules took over.
- **Warnings**: tasks that will fail as planned (e.g. a missing file).
- **Corrections** applied to an AI plan, and each **LLM round** (tokens, time, issues).
- **Rationale** labelled rule or model-generated, and an *Explain this plan* button.

### F3. The release graph on the slide
Six independent checks in parallel (change risk, tests, dependencies, secrets, code quality, API
contract), each optional, all feeding **release_gate**, which receives each one's findings through
declared inputs. The rule planner includes a check only if its file is present (e.g. `junit.xml` ->
tests).

### F4. Related topics
- **Dry run:** previewing what would happen without doing it.
- **Template-based planning vs generative planning:** fixed recipes vs model-written plans.
- **Natural-language interface:** typing a request instead of filling in forms.

---

## Part G. Slide 19: Demo: release readiness

### G1. The question
"Can we ship payments 1.5.0?" This is a **release readiness** check: before a version goes to
customers, a **quality gate** checks that it meets rules.

### G2. What each check found and what it means
| Finding | What it means | Why it blocks or warns |
|---|---|---|
| **2 failing tests** | Automated tests that check behaviour failed | The code does not do what it should |
| **1 flaky test** | A test that both passed and failed on the same commit | Untrustworthy test; hides real failures |
| **1 critical + 1 high vulnerability** | Library versions with known security flaws (matched against an advisory list by version range) | Attackers can exploit known flaws |
| **3 leaked secrets** | Keys/passwords written in code or config (masked in output) | Anyone with the code can use them |
| **Complexity 15 > 10** | A function with 15 independent paths | Hard to test and maintain; bug-prone |
| **3 breaking API changes, version 1.4.0 -> 1.5.0** | Changes that break existing API users, but only a minor version bump | **Semver** says breaking changes need a MAJOR bump (2.0.0) |

### G3. How the gate decides (exact rules)
| Gate | Blocking? | Pass condition |
|---|---|---|
| no failing tests | **yes** | failed + errors == 0 |
| flaky tests within limit | no | flaky <= 0 |
| no critical/high vulnerabilities | **yes** | critical + high == 0 (needs an advisory file) |
| medium vulnerabilities within limit | no | medium <= 5 |
| dependencies pinned | no | unpinned <= 0 |
| no secrets in code | **yes** | secret findings == 0 |
| API changes versioned correctly | **yes** | no breaking change, or a major version bump |
| complexity within limit | no | complex functions <= 5 |
| high-risk commits within limit | no | high-risk commits <= 2 |

- **NO-GO** if any **blocking** gate fails.
- **GO-WITH-RISKS** if a non-blocking gate fails **or any gate has no evidence** ("missing evidence is never a pass").
- **GO** otherwise.
Each gate reports its value, threshold, result and which check gave the evidence. The policy limits can
be changed per run.

### G4. Other facts
- The whole run took **under 0.3 s** (computed agents are fast; no model in the decision).
- The plain-language card explains the result for a manager, labelled AI-written.
- The problems were **planted** in the sample files, so we know the right answer; the agents found all of them.

### G5. Related topics
CI/CD and quality gates; semantic versioning; CVE and severity; supply-chain security; secret
scanning; cyclomatic complexity; release management; "shift left" (finding problems before release).

### G6. Lines to say
"The NO-GO is not the AI's opinion; it is rule-based on computed evidence, and it names the failing
rules. The AI only explains it."

---

## Part H. Slide 20: Demo: AI-planned incident investigation

### H1. The question
"Payments went down: why?" This is **incident investigation** (site reliability engineering, SRE).

### H2. The plan (written by the AI, validated by EAOS)
`logs` and `slo` in parallel -> `change_correlation` -> `postmortem`.
If the model forgets to pass findings between steps, EAOS wires them automatically (D-34) and records
the correction; the compiler would reject wrong wiring.

### H3. What each step computes
| Step | How | Result in the sample |
|---|---|---|
| **Log Intelligence** | Groups log lines into templates (masking IDs, numbers, IPs); counts errors per minute; a **burst** = minute above mean + 3 standard deviations with at least 3 errors | An error burst on payments |
| **SLO & error budget** | Availability target 99.9% (allowed error rate 0.1%); burn rate = window error rate / 0.001 over 5 min, 30 min, 1 h, 6 h; page if 1 h and 5 min >= 14.4 or 6 h and 30 min >= 6; breached if budget >= 100% or fast burn; onset = first interval at 14.4x the allowed rate | payments-api **breached**, checkout-web **at risk** |
| **Change correlation** | Looks at changes from 120 min before onset to 2 min after (clock skew). **strong** = same service and <= 30 min before; **moderate** = same service, or a declared dependency <= 30 min; **weak** = anything else in the window. Ranked by strength, then same service, then closeness | Top candidate **D-1043**, 2 min before onset, same service |
| **Postmortem writer** | Computed timeline, impact and candidate causes + an AI-written summary and action items, numbers checked | A blameless postmortem draft |

### H4. Related topics
- **SLI / SLO / SLA:** measured indicator / internal target / customer contract.
- **Error budget and burn rate:** the allowed failure and how fast it is used; 14.4x would use a 30-day budget in about 2 days.
- **Multi-window alerts:** the long window shows it is serious, the short window shows it is still happening (Google SRE Workbook, ch. 5).
- **Root cause analysis (RCA)** and **correlation vs causation:** a change just before the incident is a strong suspect, not proof. EAOS says so in the output.
- **Blameless postmortem:** focus on systems and process, not people.
- **MTTR (mean time to restore):** faster investigation shortens outages.

### H5. Lines to say
"Here the AI wrote the plan and EAOS validated it. Logs and SLOs locate the incident, change
correlation ranks deploys by timing and service, D-1043 is the strongest candidate, labelled as
correlation, not proof, and the postmortem mixes computed facts with a checked AI summary."

---

## Part I. Slide 21: Routing Inspector and agent page

### I1. Routing Inspector (left)
For each task in a run:
- every candidate instance with its **four features**, the **weighted contributions** and total **score**, and its **rank**;
- the **strategy** (thompson/greedy), the **posterior mean** and the **sampled reliability**;
- evidence: successes, attempts, p50 latency, in-flight count, max concurrency, status, declared capabilities;
- rejected instances with the reason; failover decisions marked.
It answers "why was this instance chosen?" for every single task.

### I2. Agent page (right)
| Field | Meaning |
|---|---|
| **Status** | ONLINE / DEGRADED / OFFLINE / DISABLED |
| **Reliability** | (successes + 2) / (attempts + 4) over the last 50 attempts |
| **Latency p50** | Median duration of successful attempts |
| **Samples** | Number of attempts the figures are based on |
| **In flight** | Attempts running right now (vs max concurrency) |
| **Contract** | Capabilities, input schema, output schema, permitted tools, timeout, retry policy |
| **Health checks** | Recent automatic checks (is the implementation loaded, are its tools available) |
| **Recent attempts** | Run, task, state, duration, error, and an "injected" badge for simulated faults |
| **Fault injection** | Set a failure rate (e.g. 70%) and/or added latency for this instance |

### I3. Fault injection and the live demo
1. Open an agent instance, set **failure rate 70%**, Apply.
2. Run a workflow several times.
3. Watch: failed attempts are labelled **injected / simulated**; **failover** moves each failed task to
   the other instance, so runs still succeed; reliability of the degraded instance drops, and Thompson
   sampling sends it less and less work.
4. Clear the fault. Faults live in memory and also clear on restart.

### I4. Formula example to quote
Instance with 50 successes in 50 attempts: (50 + 2) / (50 + 4) = **0.963**.
After 20 failures in its last 50: (30 + 2) / (50 + 4) = **0.593**, so it loses most draws.

### I5. Related topics
**Chaos engineering** (breaking things on purpose to test resilience, e.g. Netflix Chaos Monkey);
observability; explainable scheduling; audit trails.

### I6. Lines to say
"The Routing Inspector shows why every task went where it went. The agent page shows the contract and
track record. With fault injection we break one instance on purpose: failover keeps runs succeeding and
routing moves work away from it, and every injected failure is labelled as simulated."

---

## Quick numbers for slides 14-21
- Weights: capability 0.40, reliability 0.25, availability 0.15, performance 0.20
- Reliability: (successes + 2) / (attempts + 4), last 50 attempts, Beta(2, 2) prior
- Thompson draw: Beta(successes + 2, failures + 2)
- Defaults: 3 attempts, backoff from 0.5 s doubling with jitter, 60 s timeout, max parallel 4
- Release: 2 failing + 1 flaky tests, 1 critical + 1 high vulnerabilities, 3 secrets, complexity 15 > 10, 3 breaking changes on a minor bump, NO-GO, under 0.3 s
- Incident: payments-api breached 99.9%, checkout-web at risk, D-1043 strong candidate 2 min before onset
- SLO alerts: 14.4x (1 h and 5 min), 6x (6 h and 30 min)
- Routing study: slow instance 100% greedy vs 12% Thompson; broken instance 7.2 -> 4.3 runs; 100% runs succeeded
