# EAOS Architecture

_Status: target architecture for Part I, proposed 2026-11-19, pending review. The current (as-found) architecture is described in `implementation-status.md` §1._

EAOS is a **modular monolith**: one FastAPI process, one Postgres database, a React SPA. Module boundaries are drawn so the execution runtime can later move into separate worker processes (Part II) without changing the control-plane contracts.

## 1. Layers and modules

```
┌──────────────────────────── Experience ─────────────────────────────┐
│ React + Vite + TS + Tailwind: Overview · Agents · Agent Detail ·    │
│ Workflow Builder · Execution Monitor · Routing Inspector ·          │
│ Context & Artifacts · Observability · Settings                      │
└───────────────▲ REST /api/v1 ───────────────▲ WS /api/v1/runs/{id}/stream
┌───────────────┴──────── API & Identity ─────┴───────────────────────┐
│ FastAPI routers · Pydantic DTOs · API-key auth (Part I) · versioning │
└──────────────────────────────▲───────────────────────────────────────┘
┌──────────────────────── Control Plane ───────────────────────────────┐
│ registry/      Agent Registry + Contract validation                  │
│ discovery/     Capability index                                      │
│ selection/     Stage-1 eligibility filter → Stage-2 weighted ranking │
│ planning/      LLM planner → PlanSpec ; rule planner (fallback)      │
│ compiler/      PlanSpec → validated DAG (Kahn, deps, schema wiring)  │
│ policy/        (Part I: tool permissions, limits; Part II: RBAC)     │
│ runs/          Execution Manager: create/cancel runs, status         │
└──────────────────────────────▲───────────────────────────────────────┘
┌──────────────────────── Execution Runtime ───────────────────────────┐
│ scheduler/     ready-set computation, bounded asyncio semaphore      │
│ runtime/       task attempt loop: select → execute → validate → save │
│ reliability/   retry (exp. backoff + jitter), timeout, cancel, block │
│ context/       run-scoped Shared Context (DB-backed, versioned)      │
│ tools/         Tool Fabric: registered tools with permissions        │
│ telemetry/     event bus → DB events + WS fan-out + OTel spans       │
└──────────────────────────────▲───────────────────────────────────────┘
┌──────────────────────── Model & Agent Fabric ────────────────────────┐
│ agents/        BaseAgent implementations (Python, LLM-backed)        │
│ llm/           Model Gateway: OllamaProvider, CloudProvider (httpx)  │
│ (Part II)      HttpAgent adapter, MCP client                         │
└──────────────────────────────▲───────────────────────────────────────┘
┌──────────────────────── Persistence & Infra ─────────────────────────┐
│ PostgreSQL (SQLAlchemy 2 async + Alembic) · Docker Compose           │
│ Redis: Part II (distributed queue, rate limits)                      │
└──────────────────────────────────────────────────────────────────────┘
```

Proposed backend package layout (evolves `backend/app/`; existing modules move, not vanish):

```
backend/app/
  core/          config (pydantic-settings), logging, errors, ids/time utils
  db/            engine/session, models/, repositories/
  api/v1/        agents.py runs.py capabilities.py models.py health.py ws.py
  contracts/     AgentContract, AgentResult, TaskSpec, PlanSpec, enums
  registry/      ← agents/registry.py
  selection/     ← capabilities/discovery.py
  planning/      ← planner/cognitive_planner.py (becomes RulePlanner) + llm_planner.py
  compiler/      ← orchestration/task_graph.py
  runtime/       ← orchestration/engine.py (rewritten loop)
  context/       ← context/shared_context.py (run-scoped, DB-backed)
  tools/         ← tools/* (kept)
  telemetry/     ← observability/tracer.py
  llm/           new
  agents/        incident/ (8 agents), base.py
```

## 2. Core contracts

**AgentContract** (declared by every agent class; persisted in `agents` table on registration)

| Field | Purpose |
|---|---|
| `agent_id`, `name`, `version`, `description` | identity |
| `capabilities: list[str]` | discovery keys (controlled vocabulary, see `contracts/capabilities.py`) |
| `input_schema`, `output_schema` | Pydantic model → JSON Schema; used for eligibility and output validation |
| `runtime_type` | `python` \| `llm` \| `http` (P2) \| `mcp` (P2) |
| `max_concurrency` | per-agent slot limit enforced by runtime |
| `timeout_s`, `retry_policy` | defaults; task can override |
| `permitted_tools: list[str]` | Tool Fabric rejects anything else |
| `cost_hint` | relative cost for ranking |

**AgentResult**

```
status: succeeded | failed
output: dict            # validated against output_schema
findings_kind: computed | model_generated | mixed   # provenance label for UI/report
metrics: {duration_ms, tokens_in, tokens_out, cost_usd?}
error: {code, message, retryable} | None
```

Agents receive an explicit `TaskContext` (run_id, task_id, resolved inputs from declared upstream outputs, tool handle, llm handle, logger). They never read global state or scan sibling outputs.

**TaskSpec / PlanSpec** (planner output, LLM or rule-based)

```
TaskSpec: key, title, required_capabilities[], inputs: {name: "<task_key>.<output_field>" | literal},
          depends_on[], timeout_s?, retry?, optional: bool
PlanSpec: objective, tasks[TaskSpec], planner: rule|llm, model?, rationale
```

The compiler validates: unique keys, known capabilities, all `depends_on` exist, input references point to declared upstream outputs, acyclic (Kahn), and at least one eligible agent per task. Invalid LLM plans are rejected (with the error fed back once for repair) and then fall back to the rule planner.

## 3. Selection (two-stage)

1. **Eligibility (hard filter)** — capability superset · input-schema compatibility with resolved inputs · status `ONLINE` and recent heartbeat · free concurrency slot · required tools ⊆ permitted tools · policy allow. Rejected agents are recorded with a reason.
2. **Ranking** — `score = Σ wᵢ·fᵢ` over capability fit, reliability (Beta-prior success rate from `task_attempts`), latency (p50 vs. capability median), current load, cost. Weights in settings, overridable per run. Output: `SelectionDecision{chosen, ranked[], rejected[], weights, features}` persisted and shown in the Routing Inspector. Ties broken deterministically by agent_id.

No RL in the critical path. Bandit routing may be evaluated offline in Part II using the persisted decisions/outcomes.

## 4. Execution runtime

Task states: `PENDING → READY → RUNNING → SUCCEEDED | FAILED | TIMED_OUT | CANCELLED`, with `RETRYING` between attempts and `BLOCKED` for dependents of a terminally failed non-optional task.

Loop per run: compute ready set → for each ready task acquire run-level semaphore + agent slot → select agent → attempt with `asyncio.wait_for(timeout)` → validate output → write attempt + context + events in one transaction → on retryable error back off `min(cap, base·2ⁿ)·U(0.5,1.5)` → on terminal failure mark dependents BLOCKED. Run status is `SUCCEEDED`, `PARTIALLY_SUCCEEDED` (only optional tasks failed), `FAILED`, or `CANCELLED`. Cancellation sets a run-scoped event checked between steps and cancels in-flight asyncio tasks.

Runs execute as background asyncio tasks inside the API process (Part I). On startup, runs left `RUNNING` are marked `FAILED (interrupted)` — honest, since in-process execution can't resume. Part II moves the loop to workers pulling from a Redis/Postgres queue.

## 5. Model gateway

`LLMGateway.generate(messages, *, schema: type[BaseModel] | None, model, timeout, retries)` → `LLMResult{text|parsed, usage, provider, model, latency}`. Providers: `OllamaProvider` (`/api/chat`, `format: json`) and one cloud provider via httpx (OpenAI-compatible endpoint, which covers several vendors; Anthropic can be added as a second adapter). Health checks per provider; usage rows written to `llm_usage`. With no cloud key configured the gateway is local-only; with no Ollama reachable, LLM-dependent steps degrade (rule planner; report without narrative section) and say so in the output.

## 6. Data model (Part I)

`agents` · `agent_capabilities` · `agent_health_checks` · `workflows` (saved templates) · `workflow_tasks` · `runs` · `run_tasks` · `task_attempts` · `selection_decisions` · `execution_events` · `context_entries` · `datasets` (uploaded files, hash, schema) · `llm_usage`. UUID PKs, `timestamptz` UTC, FKs with indexes on `(run_id)`, `(run_id, created_at)`, `(agent_id, created_at)`. Agent performance is derived from `task_attempts` (view/materialized query), not stored as mutable floats.

## 7. Demo workflow: Enterprise Operational Incident Analysis

```
             ┌─► Statistical Analysis ──┐
Ingestion ─► Profiling ─┤                          ├─► Verification ─► Risk ─┬─► Report
             └─► Anomaly Detection ─────┘                    Research ─┘
                                         (Research runs in parallel with Verification,
                                          using profiling + anomaly summaries)
```

Calculated findings (counts, z-scores, IQR bounds, verification agreement) and model-generated interpretation (research context, narrative) are kept in separate, labelled sections of the report.
