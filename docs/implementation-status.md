# EAOS Implementation Status

## Progress log

| Date | Stage | Change | Verified by |
|---|---|---|---|
| 2026-11-19 | 0 | Git repo initialised (`main`); commit 1 is the unmodified Antigravity baseline. `.gitignore` excludes `dist/`, `node_modules/`, caches, `.env`. Runtime deps pinned (`requirements.txt`), dev deps split (`requirements-dev.txt`), `pytest.ini` so tests run from repo root or `backend/`. `.env.example` added. | 6/6 tests pass from both locations; `pip install --dry-run` resolves pins |
| 2026-11-20 | 1 | Package layout per architecture.md (`git mv`, history kept): `config→core/config`, `models/schemas→contracts/workflow`, `agents/registry→registry/`, `capabilities/discovery→selection/`, `planner/cognitive_planner→planning/rule_planner` (class renamed `RulePlanner`), `orchestration/task_graph→compiler/`, `orchestration/engine→runtime/`, `observability/tracer→telemetry/`. New: pydantic-settings config (`.env`, weight-sum validation), stdlib structured logging (text/JSON, contextvar-bound run/task ids), `ErrorCode`/`EAOSError`, contracts (`AgentContract`, `AgentResult`, `RetryPolicy`, 9-state `TaskState` + transition table, `RunState`, `TaskSpec`/`PlanSpec`). CORS wildcard regex removed (origins from `CORS_ORIGINS`). No other runtime behaviour change; contracts not yet wired into the engine. | 29/29 tests (23 new: contracts, settings, logging, API smoke incl. CORS); live uvicorn `/health` + `/orchestrate` 5/5 tasks COMPLETED; JSON log line emitted |
| 2026-11-22 | 2 | Docker Desktop 4.99 installed (engine 29.9.3, Compose v5.7). `docker-compose.yml`: `postgres:17-alpine`, host port 5433, healthcheck, init script creating `eaos_test`. SQLAlchemy 2 async + asyncpg; 13 tables (agents, agent_capabilities, agent_health_checks, workflows, workflow_tasks, datasets, runs, run_tasks, task_attempts, selection_decisions, execution_events, context_entries, llm_usage): UUID PKs, timestamptz, FKs, indexes, CHECK-constrained enums, identity `seq` on events. Alembic async env + initial migration `fb877a79ba24`. `AgentRepository` (contract upsert, all-capabilities query, health), `RunRepository` (run from PlanSpec, lifecycle-checked transitions, attempts, selections, events, versioned run-scoped context serialised by advisory lock, D-14). `/health/live`, `/health/ready` (DB + revision). Not yet used by the engine or legacy API (Stages 3–4). | 46/46 tests (16 DB tests on real Postgres, 2 readiness); upgrade→downgrade→upgrade round trip and `alembic check` (no drift); 10 concurrent context writers get versions 1..10; Postgres stopped → DB tests skip cleanly (30 pass, 16 skip); live uvicorn `/health/ready` 200 at `fb877a79ba24` |
| 2026-11-22 | 3 | Built-in agents declare real contracts (version, runtime type, concurrency, timeout, retry policy, schemas, `permitted_tools` read from the tools each agent's code actually calls). `BaseAgent.health_check` (default: permitted tools present in Tool Fabric). `AgentCatalog` (`registry/catalog.py`) links in-process implementations to the DB registry: startup upserts contracts and runs health checks; Python agents in the DB with no implementation are marked OFFLINE / not executable instead of being routed to a stand-in. `/api/v1`: agents list/get/register (validated `AgentContract`)/update/enable-disable/delete, health history + on-demand check, capability index, discovery (requires **all** capabilities; unknown capability → no candidates). Code-defined agents can't be edited or deleted through the API (409). Structured error bodies; DB connection failures → 503 `DATABASE_UNAVAILABLE`; startup tolerates a down DB; 5 s connect timeout. Tests now point the app at `eaos_test` for the whole session. Legacy routes and `/orchestrate` unchanged (still in-memory scorer). | 68/68 tests (22 new: contracts/health unit tests, v1 API on real Postgres incl. idempotent startup sync, orphan → OFFLINE, missing-tool → OFFLINE, discovery AND-semantics); Postgres stopped → 36 pass / 32 skip, v1 returns 503, legacy UI routes 200; live uvicorn on dev DB: 11/11 agents executable + ONLINE, register 201 / delete 204, rows verified with psql |
| 2026-11-24 | 4 | v1 runtime (`runtime/run_manager.py`, D-16). `POST /api/v1/runs` validates the plan (`compiler/plan_compiler.py`: cycle check), persists it and returns 202; execution continues in a background task. Per task: PENDING→READY→RUNNING→(RETRYING→RUNNING)*→SUCCEEDED/FAILED/TIMED_OUT/CANCELLED through `transition_task`; dependents of any unsuccessful task become BLOCKED (transitively, with the upstream named). Bounded concurrency (per-run `max_parallel` + per-agent `max_concurrency`). Retries only for retryable errors, exponential backoff with equal jitter; per-attempt timeout; cooperative cancel (also during waits and backoff). Every attempt, selection decision (ranked + rejected with reasons), output, context version and event is persisted. Agents get a run-scoped `TaskContext` (resolved `InputRef` inputs, run dataset, tools limited to `permitted_tools`) — fixes the cross-run corruption bug for v1. Inputs/outputs validated against the agent's JSON Schemas (`jsonschema` pinned). Startup marks runs left RUNNING by a dead process FAILED (not resumed); shutdown cancels in-flight runs with the reason. Selection is **eligibility only** (enabled, not OFFLINE, implementation loaded, implements `run`); ranking is a stated placeholder until Stage 5. Only **Data Analyst** is ported to `run()` (now counts missing values for real and refuses empty input instead of using sample data); the other 10 agents are rejected by v1 selection with reason "not ported" until Stage 8. Endpoints: runs list/get/cancel, events (`after_seq`), attempts, selections, context. Legacy `/orchestrate` unchanged. | 99/99 tests (31 new, real Postgres): dependency chain with refs, measured parallel peak = `max_parallel` (1/2/4), agent `max_concurrency`=1 enforced, two concurrent runs with identical task keys keep their own data, retry→success with 3 attempt rows, exhausted retries → FAILED + transitive BLOCKED while an unrelated branch succeeds, non-retryable not retried, timeout ×2 → TIMED_OUT, optional failure → PARTIALLY_SUCCEEDED, unroutable/legacy/disabled → NO_ELIGIBLE_AGENT with reasons, missing ref field, output-schema violation, tool outside contract, cancel while running and during backoff, cycle rejected before a run exists, crash recovery; runtime tests ×3 consecutive runs stable. Live uvicorn on dev DB: 4-task run → two profiles SUCCEEDED in parallel, unported anomaly task FAILED (NO_ELIGIBLE_AGENT), report BLOCKED, run FAILED; 16 events / 2 attempts / 2 context rows verified with psql; legacy `/orchestrate` still COMPLETED |
| 2026-11-24 | 5 | Two-stage selector (`selection/selector.py`, moved from `runtime/`). Stage 1 eligibility unchanged from Stage 4. Stage 2 ranks with `score = Σ wᵢ·fᵢ`: capability specialisation (required/declared), reliability (Beta(2,2) posterior mean over the agent's last 50 attributable attempts — failures caused by input, cancellation or the platform are excluded), availability (free concurrency slots from live in-flight counts, halved when DEGRADED), performance (median successful latency vs. the candidates' median; neutral 0.5 without history). Ties: `cost_hint`, then key. Metrics computed from `task_attempts` on every decision (`selection/metrics.py`, D-13) — the seeded EWMA floats are not used by v1. Weights from settings, overridable per run (`weights` on `POST /runs`, validated to sum to 1, stored in run options). Each decision persists weights, per-candidate features, weighted contributions and raw evidence. New: `POST /api/v1/selection/preview` (both stages, nothing executed or persisted), `GET /api/v1/agents/{key}/metrics`. Legacy `/orchestrate` still uses the old scorer. | 114/114 tests (15 new): neutral prior and evidence updates, attribution exclusions, window, specialist > generalist, reliable > unreliable, faster > slower with exact feature values, load/DEGRADED availability, deterministic ties, contributions sum to score, weights flip the outcome, invalid weights 422; on real Postgres a recorded failure lowers reliability to 0.4 and the next run is rerouted to the other agent; per-run weights stored and applied; preview persists nothing; metrics endpoint goes 0 → 1 sample after a run. Live on dev DB: preview score 0.55 = hand-computed Σ wᵢ·fᵢ from real history (2 prior attempts, p50 28 ms); after one more run, reliability 0.667 → 0.714 |
| 2026-11-24 | 6 | Model gateway (`app/llm/`, D-08, D-18). httpx adapters: `OllamaProvider` (`/api/chat`; a schema is passed as `format`, i.e. constrained decoding) and `OpenAICompatibleProvider` (`/chat/completions`, Bearer key, `response_format: json_object`). Failures classified: connection/timeout/408/429/5xx retryable, other 4xx not. `LLMGateway.generate(messages, schema=PydanticModel | json_mode, provider, model, purpose, run_id, run_task_id)`: a reply that is not valid JSON or fails the schema is retried with the validation error fed back to the model; transport failures back off. Every provider call writes one `llm_usage` row (tokens, latency, success, error; cost 0 for local, from configured prices for cloud, otherwise NULL). Local-only by default: the cloud provider exists only when `LLM_CLOUD_API_KEY` is set; requesting it otherwise fails with that reason (no silent fallback). Settings + `.env.example` entries; key held as `SecretStr`. API: `GET /api/v1/llm/health`, `POST /api/v1/llm/chat` (output labelled `model_generated`), `GET /api/v1/llm/usage` (recent calls + per-model totals). Error mapping adds OUTPUT_VALIDATION_FAILED → 502, TIMEOUT → 504. Not yet used by any agent or planner (Stages 7–8). | 132/132 tests (18 new): request shapes for both providers, failure classification ×5, price → cost / no price → NULL, Ollama health (present/missing model/down), schema reply first time, invalid→feedback→valid with tokens summed over every call that consumed tokens, 503+connect error back off then succeed, 404 stops at once, exhausted validation, unconfigured cloud refused, recorder failure tolerated, default build is local-only; API on real Postgres writes usage rows and totals. Live with real Ollama (`qwen2.5:7b`, no cloud key): health ok + cloud "not configured"; JSON classification returned on attempt 1 with 54/46 tokens recorded (cold model load ≈ 53 s on this machine); unknown model → 503 after 1 call; cloud request → 503 with reason |
| 2026-11-24 | 7 | Planner & compiler (D-07, D-19). `RulePlanner.plan_spec()` emits a `PlanSpec` with readable keys (legacy `plan()` output for `/orchestrate` unchanged); the v1 report now depends on every branch nothing else consumes (the legacy plan left parallel branches dangling). Compiler `check_plan()` returns *all* issues: cycles, unknown capabilities, no runnable agent, inputs the consuming agent does not accept, refs to output fields that are missing or unverifiable against the declared schema (nested paths included), and redundant tasks (same candidate agents + same inputs). `LLMPlanner`: prompt lists only runnable agents (description, accepted inputs, outputs) and computed dataset facts (never rows); reply validated as `PlanDraft` by the gateway, converted to `PlanSpec`, checked; issues fed back for **one** repair; then `auto` falls back to the rule planner with the reason, `llm` raises. Rule plans are returned with their issues as `warnings` (not rejected; unroutable tasks fail visibly at run time). Data Analyst now declares its real input/output schemas. API: `POST /api/v1/plans` (plan only), `POST /api/v1/runs` accepts `objective` + `planner` instead of `plan` (planning summary stored in run options and the RUN_CREATED event). | 149/149 tests (17 new): rule PlanSpec has a single sink, legacy output unchanged, all issues reported at once, invented inputs / unverifiable nested refs / redundant tasks flagged (each a regression from the live run), prompt holds only runnable agents and no data rows, valid LLM plan used, repair with issues fed back, three kinds of still-invalid plan fall back (and `llm` mode raises), unreachable model falls back with reason, rule mode never calls the model, API plans against the live registry and runs an objective end to end. Live with Ollama `qwen2.5:7b` (3 rounds of fixes driven by what the model actually produced): profiling objective → redundant 3-task plan rejected, repaired to 1 honest task (39 s); anomaly/risk/report objective → model twice relabelled profiler work as anomaly/risk tasks, both rejected, fell back to the rule plan with warnings that those agents are not runnable yet (66 s) |
| 2026-11-24 | 8 | Incident agents on real computation (D-20). New `tools/stats_tool.py` (strict CSV parsing; z-score with sample std + Tukey IQR, each result says which rule flagged it and when a rule cannot fire; robust modified-z verification with MAD → meanAD → `undetermined`; per-group stats + Pearson correlations; data-quality facts; severity bands as a declared policy); Tool Fabric is now a name→tool map. `agents/incident.py`: v1 subclasses (same ids, legacy `execute` inherited) for Data Quality, Anomaly Detection, Statistics, Verification, Risk (computed), Research (LLM, `model_generated`, health = gateway reachable) and Report (computed `facts` + optional model narrative; numbers in the narrative not found in the facts are listed). Capability claims corrected for both paths: the anomaly detector no longer claims `statistical_analysis` (it won the tie for statistics tasks), the reporter no longer claims `summarization`. Runtime: a failed **optional** task no longer blocks dependents; they run without its inputs and are told why (`ctx.unavailable_inputs`); `TaskContext` carries the model gateway, objective and task id (LLM usage rows now have `run_id`/`run_task_id`). Rule `plan_spec` wires the architecture's incident DAG through declared inputs (verification ← anomalies, risk ← confirmed + group_by, research ← summaries, report ← every task's `findings`); risk is only scored on verified anomalies; research/visualization/summarization optional. Three seeded synthetic datasets with injected problems in `samples/`. Visualization, Coordinator and Text Summarizer stay legacy-only (v1 rejects them as not ported). | 166/166 tests (17 new + 5 updated to the corrected capability model): analytics on hand-checked data including the IQR = 0 blind spot and the small-sample z limit, robust check confirm/reject/undetermined/invalid, severity bands, quality facts, timestamp columns not treated as components, narrative number check, agents chained on one dataset, no sample-data substitution, tool permissions, research labelled model-generated, report facts vs narrative, end-to-end on all three datasets (correct top component + severity each), model outage → research FAILED (optional), report SUCCEEDED computed-only, run PARTIALLY_SUCCEEDED. Live via API with Ollama `qwen2.5:7b`: all 3 datasets SUCCEEDED in 11–22 s with the injected problem ranked first; auto-planner run fell back to the rule plan (model's plan invalid twice) and succeeded; 20 model calls, 8 tied to runs. Observed limit: the payments narrative called 4 *high* anomalies "critical" — every number existed in the facts, so the number check passed (see D-20) |

Open owner decisions: D-09 (document summarisation path; recommendation (a) assumed unless told otherwise). D-03 resolved: Docker Desktop installed 2026-11-22.

Module paths in the audit tables below are the as-audited paths; the Stage 1 row says where each moved.

---

_Audit date: 2026-11-19. Baseline: the Antigravity-built "Phase 1" codebase in this folder (no git history; a copy exists at `../EAOS.zip`)._

Every claim below was checked against source, the existing test suite (`backend/tests/test_eaos.py`, 6/6 passing), and live probes run against the FastAPI app (TestClient + direct engine calls). Nothing is marked "working" just because a file or UI panel exists.

Legend: **W** working & reusable · **WR** working, needs refactor · **P** partial · **B** broken · **N** not implemented · **P2** planned for Part II

---

## 1. Existing architecture map

```
React 18 + Vite (plain JSX, hand-written CSS, lucide-react)
  App.jsx ── polls GET /health, GET /agents every 4s
          └─ POST /orchestrate (synchronous; blocks until whole DAG finishes)
                         │
FastAPI (single router, no versioning, no auth)
  routes.py ── module-level singletons:
     agent_registry (dict) · orchestration_engine · shared_context (dict) · execution_tracer (dict)
                         │
  OrchestrationEngine.execute_workflow()
     1. CognitivePlanner.plan()       keyword/regex rules → List[Task] (T1..Tn)
     2. TaskGraph.validate_dag()      missing deps + Kahn cycle check
     3. loop: get_ready_tasks()
           CapabilityDiscovery.discover_candidates()  score ALL agents, take [0]
           asyncio.gather(_execute_single_task ...)   unbounded, sleep(0.4) each
     4. agent.execute(task, context, tracer, tool_fabric) → dict
           ToolFabric → FileTool (pandas/pypdf) | PythonCalculationTool (numpy)
  State: everything in process memory; lost on restart.
```

No database, no migrations, no Docker files, no Redis, no LLM integration of any kind, no WebSocket.

## 2. Module inventory & classification

| Module | File | Status | Evidence / notes |
|---|---|---|---|
| App bootstrap, CORS | `app/main.py` | **WR** | Works. `allow_origin_regex=r"http://.*"` + `allow_credentials=True` lets any origin call the API with credentials; must tighten. Agents registered in lifespan by hard import list. |
| Config | `app/config.py` | **WR** | Env-driven selection weights. No pydantic-settings, no DB/LLM config. |
| Pydantic schemas | `app/models/schemas.py` | **WR** | Clean but thin. `Task.status` has 5 states (PENDING/READY/RUNNING/COMPLETED/FAILED) vs. required 9. No input/output schema, timeout, retry policy. String timestamps (local time, no TZ). |
| BaseAgent contract | `app/agents/base.py` | **WR** (Stage 3: contract + health check; Stage 4: v1 `run(ctx) -> AgentResult`, implemented by Data Analyst only) | Has id/name/description/capabilities + EWMA reliability/perf update. Missing: version, input/output schema, runtime_type, concurrency limit, timeout, permitted tools, standard `AgentResult`. `execute()` returns a bare dict. Health is a mutable string; `set_busy` sets availability=0.2 globally (not per-slot). |
| Agent registry | `app/agents/registry.py` → `registry/` + `registry/catalog.py` | **W** (Stage 3, v1) / **WR** (legacy dict) | Simple dict, correct for what it does. In-memory only. |
| Agents (11) | `app/agents/initial_agents.py` | mixed — see §3 | 834 lines; several agents return fabricated constants. |
| Capability discovery + selection | `app/capabilities/discovery.py` → legacy `selection/discovery.py`; v1 `selection/selector.py` + `metrics.py` | **B** (legacy, `/orchestrate` only) / **W** (v1, Stage 5) | Weighted formula is sound and tested. **No hard eligibility filter**: probe for capability `quantum_teleportation` still selects `agent-text-summarizer` (score 0.587, 0 matched caps) and the engine would execute it. Ignores health/status, concurrency, schemas, tools. "Semantic" score is substring token matching. |
| Planner | `app/planner/cognitive_planner.py` → `planning/rule_planner.py` + `planning/llm_planner.py` | **W** (Stage 7: LLM planner + rule fallback; rule planner also emits `PlanSpec`) | Deterministic keyword rules + CSV header sniffing. Produces valid DAGs. Not LLM-based. Planner inspects `dataset_csv` but FileTool silently substitutes a sample dataset when it is empty, so plan and data disagree (default demo plans no statistics branch → **no parallelism** in the flagship demo). Good candidate for the *offline fallback* planner. |
| DAG model | `app/orchestration/task_graph.py` | **W** | Kahn's algorithm, missing-dependency check, ready-set computation. Tested. Reuse as the DAG compiler core. Lacks topological-order output and failure propagation helpers. |
| Execution engine | `app/orchestration/engine.py` → legacy `runtime/engine.py`; v1 `runtime/run_manager.py` | **B** (legacy) / **W** (v1, Stage 4) | See §4. Runs DAG levels via `asyncio.gather`, but: hardcoded `asyncio.sleep(0.4)` per task; no retries, timeouts, cancellation, concurrency bound; downstream tasks left `PENDING` on failure (not BLOCKED); a `RuntimeError` for "no agent" aborts the whole request with HTTP 500 and leaves the workflow half-recorded. |
| Shared context | `app/context/shared_context.py` | **B** (legacy only; v1 uses run-scoped `context_entries`, Stage 4) | Global `task_id → workflow_id` map keyed by bare IDs like `"T1"`. **Concurrent workflows overwrite each other**: probe ran two workflows with different datasets in parallel; both reported the second dataset (50 rows, cols p,q,r). Memory never freed. |
| Tool fabric | `app/tools/fabric.py` | **WR** | Works; hardcoded if/elif over two tools; no registry, permissions, or schemas. |
| CSV/PDF loader | `app/tools/file_tool.py` | **WR** | Real pandas parsing. Silently falls back to built-in sample data on empty input and to "document_text" lines on parse error — masks bad input instead of failing validation. |
| Stats / anomaly tool | `app/tools/python_calc.py` | **W** | Real numpy z-score + IQR. Reuse. Uses population std; anomaly "severity" thresholds are ad hoc. |
| Tracer | `app/observability/tracer.py` | **WR** | In-memory event list, time-only timestamps (no date/TZ). API lets clients **delete** trace events — inappropriate for an audit trail. |
| REST API | `app/api/routes.py` | **WR** | 11 endpoints, all work. No `/api/v1` prefix, no auth, synchronous orchestrate, `/workflows/{id}` and `/workflows/{id}/context` return the same blob including the raw uploaded dataset. |
| Tests | `backend/tests/test_eaos.py` | **W** | 6 unit/integration tests, all pass (4.3s). No API tests, no failure-path or concurrency tests. Root `.pytest_cache` shows an earlier failing run from the wrong cwd. |
| Scratch scripts | `scratch/*.py` | — | Ad-hoc planner print scripts; not tests. |
| Frontend app shell | `frontend/src/App.jsx`, `Header.jsx` | **WR** | Real API calls, 6 tabs. JavaScript (not TS), no router, no Tailwind, state lost on refresh. |
| Agent registry UI | `AgentRegistryView.jsx` | **WR** | Real list/register/delete. Registered agents become `GenericCustomAgent` which executes nothing meaningful. |
| Workflow DAG view | `WorkflowGraphView.jsx`, `TaskInspectorDrawer.jsx` | **WR** | Level-based layout from real data. Only renders after the run finishes (no live updates). |
| Selection view | `AgentSelectionView.jsx` | **WR** | Renders real candidate scores. Good basis for the Routing Inspector. |
| Trace view | `ExecutionTraceView.jsx` | **WR** | Real events; exposes delete buttons (remove). |
| Context view | `SharedContextView.jsx` | **WR** | Real context dump. |
| Final result view | `FinalResultView.jsx` | **B** | Reads outputs by fixed IDs `T1..T6`, which do not match the dynamic plan; falls back to **hardcoded narrative** ("96.8% statistical confidence", "concurrently in parallel"). |
| Capability view | `CapabilityDiscoveryView.jsx` | **W** | Real aggregation over agents. |
| Unused | `MetricsOverview.jsx`, `HeroOverview.jsx` | — | MetricsOverview is not mounted. Hero is marketing copy. |
| Theme | `styles.css` | **WR** | Palette already matches the target (dark navy, restrained blue). Port tokens to Tailwind config. |
| Build | `frontend/dist`, Vite | **W** | `vite build` succeeds. `dist/` is committed build output (should be ignored). |
| Docker / Compose | `docker-compose.yml` | **P** (Stage 2) | Postgres service only; api/web images in Stage 11. |
| PostgreSQL / SQLAlchemy / Alembic | `app/db/`, `migrations/` | **W** (Stage 2) | Schema, migration and repositories tested on real Postgres; used by `/api/v1` agents (Stage 3) and runs (Stage 4). |
| Redis | — | **N** (P2) | |
| LLM gateway (Ollama/cloud) | `app/llm/` | **W** (Stage 6) | Gateway + two providers + usage accounting, tested with mocked HTTP and live Ollama. No agent or planner uses it yet (Stages 7–8). |
| WebSocket events | — | **N** | |
| Auth / API versioning | — | **N** | |
| OpenTelemetry / structured logging | — | **N** | `print()` only. |
| Version control | — | **W** (Stage 0) | Was not a git repository at audit time; initialised 2026-11-19. |

## 3. Agent-by-agent assessment

| Agent | Real processing? | Fabricated / hardcoded content | Verdict |
|---|---|---|---|
| DataAnalystAgent | Yes — loads CSV, per-column stats | `missing_values` is always `{col: 0}`; summary always says "0 missing values" | Refactor → Data Ingestion + Data Profiling agents |
| AnomalyDetectionAgent | Yes — z-score + IQR per numeric column | Reads `T1` by literal ID, then scans all outputs for a `records` key | Refactor (explicit inputs) |
| StatisticalAnalysisAgent | Yes — per-component stats | Guesses group column from a fixed name list | Refactor; add correlation (name promises it, code doesn't) |
| VerificationAgent | Minimal — re-applies `z >= 1.5` to anomalies that already passed `z >= 2.0`, so it confirms everything | `confidence: 0.968` constant; status always `VERIFIED` | **Rebuild** as genuinely independent check (e.g. robust MAD / leave-one-out recompute) |
| RiskAnalysisAgent | Partial — maps z to severity bands | `prioritized_actions` hardcoded to "PaymentGateway" text regardless of data | Refactor |
| ResearchAgent | **No** — returns three constant latency numbers | Entire output | **Rebuild** (LLM-backed, clearly labelled as model-generated; local knowledge file as offline fallback) |
| ReportAgent | Assembles real upstream numbers | "0.0% false-positive rate", hardcoded parallel-task claim, template prose, doc-mode "99.0% verification index" | **Rebuild** (deterministic facts section + optional LLM narrative, labelled) |
| TextSummarizerAgent | No summarization — selects first lines into templates | Template prose | Keep out of incident demo; decide fate (see decisions D-09) |
| DataQualityAgent | Loads data only | `quality_score: 0.995`, `missing_values_count: 0` constants | Rebuild into Data Profiling |
| VisualizationAgent | **No** | Constant chart spec `["row_4","row_8"]` | Remove from default registry or rebuild |
| CoordinatorSynthesisAgent | **No** | `integrated_agents_count: 6` constant | Remove (orchestrator's job) |
| GenericCustomAgent | No-op unless capabilities include anomaly keywords | — | Replace with HTTP agent adapter in Part II |

Static agent metadata (reliability 0.92–0.98, performance 0.89–0.96) is invented and starts every process with fake history. It must come from persisted execution history with a neutral prior.

## 4. Verified defects (probe results)

1. **Cross-run context corruption** — two concurrent `execute_workflow` calls with different CSVs both processed the second CSV. Root cause: `SharedContext._task_workflow_map["T1"]` is global.
2. **No eligibility filtering** — unmatched capability still routes to the highest-scoring unrelated agent.
3. **Demo does not run in parallel** — default prompt yields linear `T1→T2→T3→T4`; report still claims "T2 and T3 executed concurrently".
4. **Fabricated metrics** — 96.8% confidence, 0.0% false-positive rate, 99.5% quality, benchmark latencies.
5. **Failure handling** — failed task → workflow `FAILED`, but dependents stay `PENDING`, no retry, no attempt history; agent with no match raises out of the engine (HTTP 500).
6. **Artificial latency** — `asyncio.sleep(0.4)` in every task plus `sleep(0.1–0.2)` inside several agents.
7. **Synchronous orchestration** — `POST /orchestrate` holds the HTTP request open for the whole run; UI cannot show live progress.
8. **Agent coupling by output shape** — downstream agents find inputs by scanning for keys like `"anomalies"`/`"records"`; contradicts the "replaceable agents" requirement.
9. **Silent input substitution** — empty or malformed input silently becomes the sample dataset or "document text".
10. **Audit trail is mutable** — trace events can be deleted via API.
11. **Timestamps** — local time strings without date/TZ.

## 5. Database & API assessment

- **Database:** none. All state (agents, runs, context, traces) is process memory. Required Part I entities: agents, agent_capabilities, agent_health, agent_performance (or derived from attempts), workflows, workflow_tasks, runs, task_executions, task_attempts, execution_events, context_entries, artifacts (P2), llm_usage, audit_log (P2).
- **API:** functional but unversioned, unauthenticated, synchronous. Target shape: `/api/v1/...`; `POST /runs` returns `202 {run_id}`; `GET /runs/{id}`, `/runs/{id}/tasks`, `/runs/{id}/events`, `/runs/{id}/context`, `/runs/{id}/selections`; `POST /runs/{id}/cancel`; `WS /api/v1/runs/{id}/stream`; `/agents`, `/agents/{id}`, `/agents/{id}/health`; `/capabilities`; `/selection/preview`; `/models/health`; `/health/live`, `/health/ready`. Keep the old routes temporarily as thin shims so the current UI keeps working during migration.

## 6. Dependency & technology assessment

| Item | Current | Assessment |
|---|---|---|
| Python | 3.12.10 locally | Good. |
| fastapi, uvicorn, pydantic v2 | Unpinned `>=` | Keep; pin via lock (pip-tools or uv). |
| pandas, numpy | Used for real work | Keep. |
| pypdf | PDF text extraction for doc mode | Keep only if document mode is retained (D-09). |
| python-multipart | Unused (no form/file endpoint) | Will be used when CSV upload moves to multipart. |
| Node | v24.15.0 | Fine. |
| react 18, vite 5, lucide-react | JS only | Add TypeScript, Tailwind, React Router, TanStack Query (justified: server-state caching/polling replaces hand-rolled `setInterval`). Graph: React Flow (`@xyflow/react`) for the DAG view — justified, hand-rolled layout won't scale. |
| Missing backend deps | — | SQLAlchemy 2 (async) + asyncpg, Alembic, pydantic-settings, httpx (LLM + HTTP agents), structlog, opentelemetry-sdk/instrumentation-fastapi, pytest-asyncio. No LangChain/LlamaIndex: a ~300-line gateway is clearer and easier to defend. |
| Docker | Not installed | **Blocker for Postgres/Compose verification on this machine.** Need Docker Desktop (WSL2) or a native PostgreSQL install. |

## 7. Part I gap analysis (against the brief's Part I list)

| Part I requirement | Today | Gap |
|---|---|---|
| Working backend/frontend | Yes (in-memory) | Persist, version API, async runs |
| Database | None | Full schema + Alembic |
| Actual agent execution | Partly real, partly fabricated | Rebuild 8 incident agents on real computation |
| DAG workflows + parallelism | Engine supports it; demo doesn't exercise it | Explicit incident DAG with parallel branches; bounded concurrency |
| Agent contract | Minimal | Full contract + AgentResult + schema validation |
| Two-stage selection | Stage 2 only | Hard filter, history-derived metrics, configurable weights, explanation object, persisted decisions |
| Local + cloud LLM | None | Model gateway (Ollama + one cloud adapter), JSON mode + Pydantic validation, usage tracking |
| LLM planner with validation | Rule-based only | LLM planner → validated DAG; rule planner as fallback |
| Reliability (9 states, retry, timeout, cancel) | 5 states, none of the rest | Implement in engine + attempts table |
| Persistent execution state | None | Runs/tasks/attempts/events/context in Postgres |
| Telemetry | In-memory trace | Persisted events, structured logs, OTel spans, WebSocket stream |
| Dashboard (9 screens, TS/Tailwind) | 6 JS tabs | Port + add Agent Details, Workflow Builder, Routing Inspector, Settings, live monitor |
| Docker deploy | None | Dockerfiles + compose (api, web, postgres, ollama optional) |
| Tests | 6 unit tests | API, persistence, failure, concurrency, selection, planner-validation tests |

Rough completion against Part I scope: **~25–30%** (the DAG core, stats tooling, scoring formula and UI skeleton are real; persistence, LLM, reliability, contracts and most of the demo's agent logic are not).
