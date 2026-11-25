# EAOS Architecture

_Status: describes the system as built (Part I, commit range up to 2026-11-26). The original target design of
2026-11-19 is in git history; where the build differs from it, the reason is a numbered decision in
[decisions.md](decisions.md) (D-xx below). What each module's status is and how it was verified:
[implementation-status.md](implementation-status.md). Measured behaviour: [evaluation.md](evaluation.md)._

EAOS is a **modular monolith**: one FastAPI process (control plane and execution runtime), one PostgreSQL database
and a React single-page dashboard, packaged as three containers. Module boundaries are drawn so the runtime can later
move into separate worker processes (Part II) without changing the API or the contracts.

## 1. Overview

```
 Browser ── http://localhost:8080 ──► web (nginx: dashboard + same-origin proxy for /api and WebSockets)
                                          │
                                          ▼
 ┌────────────────────────────── api (FastAPI, one process) ─────────────────────────────────┐
 │ API & identity   /api/v1 REST + 2 WebSocket streams · API-key auth · error mapping          │
 │ Control plane    registry/ · planning/ (LLM + rule) · compiler/ · selection/               │
 │ Runtime          runtime/run_manager (DAG execution, retries, failover) · faults · context  │
 │ Agents & tools   agents/ (24 agents × 2 instances) · tools/ (Tool Fabric, permissioned)     │
 │ Model gateway    llm/ (Ollama, OpenAI-compatible cloud) → llm_usage                         │
 │ Telemetry        telemetry/bus (commit-driven events) · OpenTelemetry spans · JSON logs     │
 └───────────────────────────────────────────┬───────────────────────────────────────────────┘
                                             ▼
                     postgres (17): registry, runs, attempts, decisions, events, context, usage
                     Ollama on the host (optional): qwen2.5:7b for planning and narratives
```

A **run** is one objective plus its input files (artifacts). It is planned into a task graph, every task is routed to
an agent instance, the graph executes with as much parallelism as dependencies allow, and every step is persisted
and streamed.

## 2. Backend modules (`backend/app/`)

| Package | Responsibility | Key files |
|---|---|---|
| `core/` | settings (pydantic-settings, `.env`), structured logging, error codes, API-key auth, backoff | `config.py`, `auth.py`, `keys.py`, `errors.py` |
| `contracts/` | domain types shared by every layer: agent contract and result, plan, task/run states, selection weights | `agent.py`, `plan.py`, `enums.py`, `selection.py` |
| `db/` | SQLAlchemy 2 async models, repositories (they flush, callers commit), session; Alembic migrations in `migrations/` | `models/`, `repositories/` |
| `registry/` | agent catalog: implementations loaded in this process, declarations persisted in PostgreSQL (D-15) | `catalog.py` |
| `agents/` | `BaseAgent` and the 24 built-in agents, each run as two instances (D-25, D-32) | `builtin.py`, `sre.py`, `release.py`, `operations.py`, `incident.py`, `documents.py` |
| `tools/` | Tool Fabric: named tools an agent may call only if its contract permits them | `fabric.py`, `sre_tool.py`, `security_tool.py`, … |
| `planning/` | LLM planner with validation, corrections, repair and rule fallback; rule planner with workflow templates | `llm_planner.py`, `rule_planner.py`, `workflows.py` |
| `compiler/` | plan checks: acyclic graph, routable capabilities, accepted inputs, input types, file-name inputs, refs to declared outputs | `plan_compiler.py` |
| `selection/` | two-stage selection (eligibility, ranking), history-derived metrics, greedy or Thompson strategy | `selector.py`, `metrics.py` |
| `runtime/` | run manager (scheduling, attempts, timeouts, retries, failover, cancellation, BLOCKED propagation), task context, fault injection | `run_manager.py`, `context.py`, `faults.py` |
| `llm/` | model gateway: providers, JSON/schema validation, retries, health, usage accounting (D-08, D-18) | `gateway.py`, `providers.py` |
| `telemetry/` | event bus woken after commit, OpenTelemetry spans | `bus.py`, `otel.py` |
| `api/` | `/api/v1` routers, health probes, error-to-HTTP mapping | `v1/*.py`, `health.py`, `errors.py` |

Dependency direction: `api → planning/compiler/selection/runtime → agents/tools/llm → contracts/core`, with `db` used
through repositories. Agents never import the runtime; they see only their `TaskContext`.

## 3. Core contracts

**AgentContract** (declared by every agent, validated on registration, persisted in `agents.contract`):
identity (`agent_id`, `name`, `version`, `description`), `capabilities`, `input_schema` / `output_schema` (JSON
Schema), `runtime_type` (`python`, `llm`; `http`/`mcp` reserved for Part II), `max_concurrency`, `timeout_s`,
`retry_policy`, `permitted_tools`, `cost_hint`. Inputs that take the *name* of a run artifact are marked
`x-eaos-artifact` (D-31).

**AgentResult**: `status`, `output` (validated against `output_schema`), `findings_kind` (`computed`,
`model_generated` or `mixed`: the provenance label shown everywhere), `metrics`, `error {code, message, retryable}`.
Every enterprise agent returns `summary`, `findings` (compact, consumable by other agents) and `details`.

**TaskContext** (all an agent can see): run and task ids, objective, resolved `inputs` (literal values or upstream
outputs by reference), the run's artifacts (`ctx.artifact(name)`, `ctx.source(default)`), `ctx.tools` restricted to the
contract's permitted tools, `ctx.generate(...)` for model calls, and `unavailable_inputs` (upstream optional tasks that
failed). Agents never read global state or other tasks' outputs (D-06).

**PlanSpec / TaskSpec**: `objective`, `planner` (`rule`, `llm`, `manual`), `model`, `rationale`, and tasks with `key`,
`title`, `required_capabilities`, `inputs` (`{"ref": "<task>.<field>"}` or a literal), `depends_on`, `optional`,
optional `timeout_s` / retry override. Structural rules (unique keys, known dependencies, refs listed in
`depends_on`) are enforced by the model itself.

## 4. Planning (D-07, D-19, D-30, D-31)

```
objective + artifact names
   │
   ├─ planner="rule" ───────────────────────────────► rule planner: workflow template chosen from the
   │                                                    objective's wording and the artifacts supplied
   └─ planner="llm"/"auto"
        LLM draft (JSON, schema-validated by the gateway)
          → deterministic corrections, each recorded:
              implied dependencies added · task names used as values → <task>.findings ·
              invented settings dropped (only artifact names / values stated in the objective survive) ·
              single value → list, numeric string → number (per input schema)
          → compiler checks (§5)
          → issues? one repair round with the issues fed back
          → still invalid: "llm" mode fails with INVALID_PLAN; "auto" falls back to the rule planner and says why
```

The rule planner covers seven workflows (incident analysis on a dataset, production incident investigation, release
readiness, DORA delivery metrics, cost and capacity, access review, document summary; `docs/agents.md`). Analysis steps
that feed an aggregator (release gate, postmortem) are optional, so one bad input does not block the decision: the
aggregator reports what it could not evaluate.

## 5. Plan compiler

`check_plan` returns every problem at once (empty list = runnable): cycles (Kahn); unknown capabilities or no runnable
agent; two tasks that would do identical work; inputs the agent does not accept; literal values that violate the
input schema; a referenced output whose type the input does not accept; a task's output wired into a file-name input,
or a file name that was not supplied; refs to fields the producer does not declare. Every plan (rule, manual or LLM) passes the graph
check (acyclic, known dependencies) before a run is created. The full checks reject LLM plans (feeding the repair
round); for rule plans they are returned as warnings, and a task no agent can run then fails visibly at run time with
`NO_ELIGIBLE_AGENT` rather than being routed elsewhere.

## 6. Selection and routing (D-13, D-17, D-32)

Every task is routed at run time, not at planning time.

1. **Eligibility (hard filter).** An instance is eligible only if it declares *every* required capability, is enabled,
   not OFFLINE, has an implementation loaded, and (on failover) has not already failed this task. Ineligible
   instances are recorded with the reason. No eligible instance: the task fails with `NO_ELIGIBLE_AGENT`; it is never
   routed to an unrelated agent.
2. **Ranking.** `score = Σ wᵢ·fᵢ`, weights in settings (capability 0.40, reliability 0.25, availability 0.15,
   performance 0.20), overridable per run:
   * capability: required / declared capabilities (specialists beat generalists);
   * reliability: from the instance's last 50 attributable attempts with a Beta(2, 2) prior. **Greedy** uses the
     posterior mean; **Thompson** (default) uses one sample from Beta(successes + 2, failures + 2), so uncertain
     instances are sometimes tried and the choice converges on the one that succeeds;
   * availability: free concurrency slots now, halved when DEGRADED;
   * performance: median successful latency relative to the other candidates (0.5 without history).
3. **Persistence.** Each decision stores the weights, strategy, every candidate's features, contributions and raw
   evidence, and the rejected list; the dashboard's Routing Inspector shows it, and `POST /selection/preview` computes
   one without running anything.

**Instances and failover.** Each built-in agent runs as `AGENT_INSTANCES` (default 2) instances with their own
registry rows, concurrency slots and history. When an attempt fails with a retryable error and another eligible
instance has not failed this task, the retry moves to it immediately and the switch is recorded as a second decision.

**Fault injection.** An operator can make one instance fail a share of attempts or add latency
(`PUT /agents/{key}/fault`). Injected failures are real failed attempts of that instance, so routing reacts, but each
is labelled `injected: true` / "simulated fault" in records, events and the dashboard.

## 7. Execution runtime (D-16)

Task states and allowed transitions (enforced by the repository):

```
PENDING ──► READY ──► RUNNING ──► SUCCEEDED
   │          │          ├──────► FAILED / TIMED_OUT
   │          │          ├──────► RETRYING ──► RUNNING   (same or another instance)
   │          │          └──────► CANCELLED
   └──► BLOCKED (a required upstream task ended FAILED / TIMED_OUT / BLOCKED / CANCELLED)
```

Per run: compute the ready set; for each ready task acquire the run's parallelism slot (`max_parallel`) and the
instance's concurrency slot; resolve inputs from upstream outputs; select an instance; validate inputs against its
schema; run the attempt under `asyncio.wait_for(timeout)`; validate the output against `output_schema`; persist the
attempt, the task state, a versioned context entry and events. Retryable failures back off
`min(cap, base·2ⁿ)·U(0.5, 1.5)` (no backoff when failing over). Run outcome: `SUCCEEDED`, `PARTIALLY_SUCCEEDED` (only
optional tasks failed), `FAILED` or `CANCELLED`. Cancellation is checked between steps and cancels in-flight attempts.

Runs execute as asyncio tasks inside the API process. On startup, runs left RUNNING are marked FAILED (interrupted):
in-process execution cannot resume, and saying so is better than pretending (distributed workers are Part II).

**Shared context** is run-scoped and append-only: each write is a new version of a key, serialised per key with a
PostgreSQL advisory lock (D-14). Agents receive only what their task's inputs reference.

## 8. Model gateway (D-08, D-18)

`generate(messages, schema=…, purpose=…)` → text or a Pydantic-validated object, with provider, model, attempts,
tokens, cost and latency. Providers: Ollama (`/api/chat`, JSON mode) and any OpenAI-compatible endpoint (only if
`LLM_CLOUD_API_KEY` is set; otherwise local-only). Retries with backoff on transient errors; every call, failed or
not, is a row in `llm_usage` linked to its run. Model output is always labelled `model_generated`; agents that write
narratives check the numbers in them against computed facts and list the unsupported ones.

## 9. Events, streaming and tracing (D-21)

Every state change appends an `execution_events` row with a per-database sequence number. The event bus is woken
*after commit*, so a WebSocket client never sees an event that was rolled back. Two streams: one run
(`/runs/{id}/stream`) and all runs (`/events/stream`); clients resume with `after_seq` and the server replays from
the database, so a reconnect loses nothing. OpenTelemetry spans cover plan, run, task, selection, attempt and model
call (console or OTLP exporter); logs are structured JSON with run and task ids bound.

## 10. Security (D-28)

API keys from `EAOS_API_KEYS` (`label=key`, at least 24 characters; the example placeholder is rejected). Only SHA-256
digests are kept and compared in constant time. REST takes `Authorization: Bearer` or `X-API-Key`; WebSockets carry the
key in the `Sec-WebSocket-Protocol` handshake (`eaos.key.<key>`), never in a URL, and a bad key closes with 4401.
Wrong keys are throttled per address (429). Production refuses to start without keys; settings errors never echo
values. Only `/health/*` and `/api/v1/auth/status` are public. Agents can call only their permitted tools. Not done:
roles/scopes, SSO, TLS (put a TLS proxy in front), secret rotation without restart.

## 11. Data model (PostgreSQL, Alembic)

| Table | Holds |
|---|---|
| `agents`, `agent_capabilities` | registry: contract, status, enabled flag, capability index |
| `agent_health_checks` | health check history per instance |
| `runs`, `run_tasks` | runs (objective, planner, options incl. planning record, weights, strategy, created_by) and their tasks (state, inputs, output, provenance, error) |
| `task_attempts` | every attempt: instance, timing, state, error (incl. `injected`), tool calls; the source of all reliability and latency metrics (D-13) |
| `selection_decisions` | every routing decision with features and evidence |
| `execution_events` | the audit log and stream source, ordered by `seq` |
| `context_entries` | versioned run context |
| `datasets` | uploaded CSV datasets and named artifacts (content, sha256) |
| `llm_usage` | every model call: provider, model, purpose, tokens, cost, latency, outcome |
| `workflows`, `workflow_tasks` | saved workflow templates: schema exists, not used yet (templates live in `planning/workflows.py`) |

UUID keys, `timestamptz` in UTC, indexed by run and by agent and time. Agent performance is never stored as a number on
the agent; it is recomputed from `task_attempts` for every decision.

## 12. API (`/api/v1`)

| Area | Endpoints |
|---|---|
| Runs | `POST /runs` (plan or objective; 202), `POST /plans` (plan only), `GET /runs`, `GET /runs/{id}`, `POST /runs/{id}/cancel`, `GET /runs/{id}/events`, `/selections`, `/context`, `/tasks/{key}/attempts` |
| Streams | `WS /runs/{id}/stream`, `WS /events/stream` |
| Registry | `GET/POST /agents`, `GET/PUT/PATCH/DELETE /agents/{key}`, `/agents/{key}/health`, `POST /agents/{key}/health-check`, `GET /capabilities`, `GET /discovery`, `GET /agents/{key}/metrics`, `/attempts` |
| Routing | `POST /selection/preview`, `GET /faults`, `PUT/DELETE /agents/{key}/fault` |
| Models | `GET /llm/health`, `POST /llm/chat`, `GET /llm/usage` |
| System | `GET /overview`, `/settings`, `/samples`, `/sample-bundles`, `GET /auth/status`, `/auth/whoami`; probes `/health/live`, `/health/ready` |

## 13. Dashboard (`frontend/`, D-11, D-22, D-23)

React 18 + TypeScript (strict) + Tailwind v4, TanStack Query, React Router, React Flow for task graphs. Ten pages:
Overview, Agents, Agent detail (metrics, attempts, health, fault injection), Workflow Builder (scenarios, plan preview,
run), Runs, Run monitor (live graph, event log, per-task output with provenance badges), Routing Inspector, Context &
Artifacts, Observability (model usage), Settings. It talks only to `/api/v1` through the same-origin proxy, keeps the
API key in `sessionStorage`, and never shows a number the API did not return. Sand (light) and Charcoal (dark) themes.

## 14. Deployment (D-27)

`docker compose up -d --build` starts `postgres` (17, port 5433), `api` (port 8001; migrations run at start; health
check on `/health/ready`) and `web` (nginx, port 8080, proxies `/api` including WebSocket upgrades). Ollama runs on the
host by default (an `ollama` compose profile exists). `scripts/smoke_test.py` checks a running stack end to end with
the standard library only.

## 15. Evaluation (D-29)

`evaluation/` holds a black-box harness (planted ground truth as checks, planner rewordings, LLM end-to-end runs,
fault injection, timings) and an in-process routing study. Results are committed under `evaluation/results/`; method
and numbers are in [evaluation.md](evaluation.md).

## 16. Known limits and Part II

Single process (no distributed workers or resumable runs); in-process agents only (registered contracts without code
are stored but not executable; HTTP/MCP agents are Part II); one role for all API keys; synthetic evaluation data;
only reliability (not latency) is sampled in Thompson routing; saved workflow templates not exposed. Roadmap:
[roadmap.md](roadmap.md).
