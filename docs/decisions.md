# EAOS Architecture Decisions

Lightweight ADR log. Status values: **Proposed** (awaiting review), **Accepted**, **Superseded**. All entries below were proposed on 2026-11-19 after the repository audit.

Owner approved the audit decisions on 2026-11-19. D-03 resolved 2026-11-20 (Docker Desktop). D-09 (document path) remains open.

---

### D-01 Evolve the existing codebase in place; no rewrite — Accepted 2026-11-19
The DAG core (`task_graph.py`), statistics tooling (`python_calc.py`), CSV loading, the weighted scoring formula and the UI skeleton are real and tested. Rewriting them gains nothing. Files are moved into the new package layout and refactored behind tests. Rebuilt outright: `engine.py` run loop, `shared_context.py`, and agents whose output is fabricated (see implementation-status §3).

### D-02 Put the project under git before any change — Accepted, done 2026-11-19
The folder has no version control; `../EAOS.zip` is the only backup. First commit = audited baseline, so every later change is reviewable and reversible.

### D-03 PostgreSQL + SQLAlchemy 2 (async, asyncpg) + Alembic — Accepted 2026-11-20
Mandated stack; async fits the asyncio runtime. Tests run against a real Postgres rather than SQLite, to avoid dialect drift (UUID, JSONB, timestamptz). **Environment: Docker Desktop (WSL2 backend)**, chosen by the owner 2026-11-20. Postgres runs as a Compose service for both development and tests, so the same file also serves the Part I Docker deliverable. Docker Desktop 4.99 installed via winget on 2026-11-22 with the owner's permission. Postgres listens on host port **5433** (not 5432) so it can't collide with a native install. Enums are stored as VARCHAR + CHECK constraints rather than native PG enums, so adding a state is a one-line migration.

### D-04 Redis deferred to Part II — Accepted 2026-11-19
Part I runs execution in-process; nothing needs a broker or shared cache yet. Adding Redis now would be an unused container. It enters with distributed workers.

### D-05 Asynchronous run API + WebSocket stream — Accepted 2026-11-19
`POST /api/v1/runs` returns 202 with `run_id`; execution continues in a background task; events are persisted and pushed over WebSocket. Replaces the blocking `POST /orchestrate`, which is kept as a deprecated shim until the new UI lands.

### D-06 Run-scoped context passed explicitly to agents — Accepted 2026-11-19
Fixes the verified cross-run corruption bug (global `task_id → workflow_id` map). Agents get a `TaskContext` with resolved inputs from declared upstream fields instead of searching all outputs for magic keys.

### D-07 Planner = LLM planner with mandatory validation, rule planner as fallback — Accepted 2026-11-19
The existing keyword planner is retained as `RulePlanner` (offline mode, and fallback when an LLM plan fails validation twice). LLM output is parsed into `PlanSpec` (Pydantic) and passed through the same compiler/validator as any other plan.

### D-08 Model gateway built on httpx, no LangChain/LlamaIndex — Accepted 2026-11-19
Needs: two providers, JSON mode, schema validation, retries, usage tracking. ~300 lines of owned code are easier to test and explain in a viva than a framework. Cloud adapter targets the OpenAI-compatible chat API first (works with many vendors); an Anthropic adapter can be added behind the same interface.

### D-09 Document/PDF summarization path — Proposed (needs owner decision)
The current build has a PDF ingestion + "summarizer" path that is mostly templated text. Options: (a) keep it as a separate, honest LLM-backed `document_summarization` agent outside the incident demo; (b) drop it from Part I. Recommendation: (a), low effort once the gateway exists. Not removing without approval.

### D-10 Remove fabricated values and filler agents — Accepted 2026-11-19
Hardcoded confidence (96.8%), FPR (0.0%), quality (99.5%), benchmark latencies, chart specs, and the Visualization/Coordinator agents that do no work. Seeded agent reliability/performance numbers replaced by history-derived metrics with a neutral prior. Required by the "no fabricated telemetry" rule.

### D-11 Frontend: incremental migration to TypeScript + Tailwind — Accepted 2026-11-19
Add TS (`allowJs`) and Tailwind, port screen by screen, reusing the existing colour tokens (already on-brief). Add React Router and TanStack Query (server-state polling/caching), and `@xyflow/react` for the DAG view. Remove trace-delete UI.

### D-12 Authentication in Part I = static API key(s) from env — Accepted 2026-11-19
Enough to stop the API being open, without building user management. OIDC/RBAC/tenancy in Part II.

### D-13 Agent performance derived, not stored — Accepted 2026-11-19, implemented Stage 5 (`selection/metrics.py`)
Reliability/latency are computed from `task_attempts` (rolling window, Beta(2,2) prior) rather than mutable floats on the agent row, so they are auditable and survive restarts.

### D-14 Shared context = append-only versioned rows, serialised per key with an advisory lock — Accepted 2026-11-22
Each write adds `(run_id, key, version+1)`; nothing is overwritten, so the Context screen can show history and a failed task can't corrupt an earlier value. An optimistic retry-on-unique-violation approach was tried first and **failed under test** (4 concurrent writers exhausted 3 retries). It was replaced by `pg_advisory_xact_lock(hash(run, key))`, which serialises only writers of the same key, holds until the caller's transaction ends, and gives gap-free versions (verified with 10 concurrent writers).

### D-15 Registry split: implementations in process, declarations in PostgreSQL — Accepted 2026-11-22
Python agent code can't live in a database, so `AgentCatalog` holds loaded implementations and the `agents` table holds contracts, capabilities and health. Startup upserts every built-in contract (idempotent). A registered contract with no loaded implementation is stored **not executable / OFFLINE** with the reason, which is the honest state until HTTP/MCP agents (Part II) make API-registered agents runnable. This replaces the legacy `GenericCustomAgent` pattern for v1 (it executed nothing meaningful). Code-defined agents can only be enabled/disabled via the API, not edited or deleted, because the next restart would silently revert the change.

### D-16 v1 runtime design — Accepted 2026-11-24
* **Agent interface.** The run manager calls `BaseAgent.run(ctx: TaskContext) -> AgentResult`. Legacy agents implement only `execute()` (SharedContext + magic keys) and are **rejected by v1 selection with the reason "not ported"** rather than wrapped in an adapter, because their outputs still contain fabricated values (D-10). Data Analyst is ported now; the rest follow in Stage 8. Legacy `/orchestrate` keeps using `execute()` until the UI moves to v1 (Stage 10).
* **Cancellation is cooperative.** A per-run event is raced against slot waits, agent execution and backoff sleeps; only the agent coroutine is ever cancelled, never a coroutine in the middle of a DB write.
* **Retries.** Only errors marked retryable (TIMEOUT, AGENT_ERROR, PROVIDER_UNAVAILABLE by default; agents may override) are retried, up to the task's or agent's `RetryPolicy.max_attempts`, with delay `min(max, base·2^(n-1))` and equal jitter (uniform in [d/2, d]). Each attempt is its own `task_attempts` row.
* **Run outcome.** SUCCEEDED if every task succeeded; PARTIALLY_SUCCEEDED if only `optional` tasks did not; otherwise FAILED. CANCELLED if cancelled. A task that did not succeed BLOCKs all its transitive dependents.
* **Restart.** Runs left RUNNING by a dead process are marked FAILED at startup with that reason; they are **not resumed** in Part I (resumption needs idempotent agents).
* **Lifecycle table change.** Added RETRYING → FAILED, so a task interrupted during backoff by a non-retryable problem is recorded as failed, not silently cancelled.
* **Selection placeholder.** Stage 4 selection applies the final eligibility rules (enabled, not OFFLINE, implementation loaded, implements `run`, all capabilities) and records ranked/rejected lists, but ranks by `cost_hint, agent_key`, labelled `eligibility_only` in the stored decision. Stage 5 replaces the ranking.
* **New dependency: `jsonschema` 4.26.** Agent contracts carry JSON Schemas for inputs/outputs; the runtime validates against them. Small, standard, already present transitively.

### D-17 Ranking features and their limits — Accepted 2026-11-24
* **Four features, the four existing weights.** `WEIGHT_CAPABILITY/RELIABILITY/AVAILABILITY/PERFORMANCE` keep their meaning, so `.env` files stay valid. Cost is a tie-breaker rather than a fifth weighted feature: no agent yet has a measured cost (LLM token cost arrives with the gateway in Stage 6, when it can become a feature).
* **Capability fit = specialisation.** Every eligible agent has all required capabilities, so "match %" would always be 1.0; required/declared is what actually differs between candidates.
* **Attribution.** Failures with code INVALID_INPUT, CANCELLED or INTERNAL don't count against an agent, because they describe the request or the platform.
* **Relative latency.** Performance is ref/(ref+p50) against the candidates' median, so it is unit-free and 0.5 means "typical". Agents without history get exactly 0.5 and the decision says so (`latency_history: false`).
* **Known limits (Part I).** Load is per process (no shared state until Redis, D-04). The agent chosen for a task is kept for all of its retries; failing over to the next-ranked agent on retry is a possible later improvement. Metrics are recomputed per decision (one indexed query per eligible agent), which is fine at Part I scale; a materialised view is the upgrade path.

### D-18 Model gateway behaviour — Accepted 2026-11-24
* **No silent provider fallback.** If the requested provider is unavailable the call fails with the reason. Falling back would change which model produced the text, and the provenance of model-generated content must stay accurate. Callers that can degrade (rule planner, report without narrative) decide that themselves.
* **Structured output = constrain, then validate.** Ollama receives the JSON Schema as `format`; the cloud adapter uses `json_object` mode (the most widely supported). In both cases the reply is parsed and validated with Pydantic; an invalid reply is sent back with the error and retried immediately (no backoff); transport failures back off.
* **Usage is per provider call**, including failed and rejected calls, so the table shows what was really spent. `cost_usd` is 0 for local models, computed from configured per-million-token prices for cloud, and NULL when no price is configured.
* **Local-only default.** `LLM_DEFAULT_PROVIDER=ollama`; the cloud adapter is created only when a key is present. Tests never touch a real model (httpx `MockTransport`).
* **Cold start.** The first call to a local 7B model took about 53 s on the development machine (model load). LLM-dependent steps need timeouts sized for that (default `LLM_TIMEOUT_S=120`).

### D-19 Planning validation and its limits — Accepted 2026-11-24
* **Strict for LLM plans, advisory for others.** LLM plans must pass `check_plan` (one repair round, then rule fallback in `auto` mode). Rule and manual plans are not rejected for unroutable tasks; their issues are shown as warnings and those tasks fail visibly at run time, so nothing is hidden and the deterministic demo plan stays usable while agents are being ported.
* **Checks were driven by real model output.** Three live rounds with `qwen2.5:7b` exposed (1) inputs the agent doesn't accept, (2) references into undeclared nested fields, (3) the same agent given several differently-titled tasks with identical work. Each is now a mechanical check with a regression test.
* **Known limit: titles are model-generated.** No mechanical check can prove a task title truthfully describes its agent's work (the model labelled profiler tasks "Detect anomalies"). Mitigations: the redundancy check, the prompt rule, the agent and its capabilities shown next to every task, and findings derived from agent outputs rather than titles (Stage 8 report). The problem also shrinks once real anomaly/risk/report agents exist for the model to use.
* **Planning is synchronous in `POST /runs`.** An LLM plan takes ~20–70 s on the local 7B model; execution is still asynchronous. Moving planning into the background run is a possible later change.
* **Planning usage is recorded in `llm_usage` with `purpose='planning'` but without `run_id`**, because the run doesn't exist yet when planning happens; the per-round model, tokens and latency are stored in the run's `options.planning` instead.

### D-20 Incident agents: computation, provenance and limits — Accepted 2026-11-24
* **Subclass, don't rewrite.** v1 agents subclass the legacy classes, so ids, registry rows and the legacy `execute` used by `/orchestrate` are unchanged until Stage 10. Their capability lists were corrected for both paths, because the anomaly detector claiming `statistical_analysis` made it win statistics tasks on a tie-break.
* **One tool for analysis.** All computation goes through `stats_tool`, so `permitted_tools` is accurate and enforced. Results carry their method and thresholds.
* **Verification is independent.** It uses median/MAD (modified z, 3.5), sharing no statistic with the detector (mean/std, quartiles). The agreement rate is therefore evidence, not a tautology (the legacy verifier re-applied a weaker version of the same test).
* **Known statistical limits are reported, not hidden.** With n values |z| ≤ (n−1)/√n, so the z rule can't fire in small samples; when IQR = 0 Tukey's rule is disabled, so a lone spike in an otherwise constant column is not flagged. Each column's result says which rules were active.
* **Severity bands are a policy** (|modified z| ≥ 10 critical, ≥ 6 high, ≥ 3.5 medium), returned with every risk result. They are not a measured probability.
* **Optional tasks.** A failed optional task (research needs a model) does not block dependents. The report runs without that input and lists what is missing and why, and the run ends PARTIALLY_SUCCEEDED. This matches architecture §4.
* **Narrative checking has a limit.** The report lists narrative numbers that do not occur in the computed facts. It cannot detect a correct number attached to the wrong label: live, the model wrote "4 critical anomalies" where the facts said 6 critical and 4 high. The narrative is therefore always labelled model-generated and shown beside, never instead of, the computed facts. Research notes from the 7B model were generic; they are labelled and optional.
* **Demo data is synthetic** (`samples/generate.py`, fixed seeds) with injected ground truth, so tests can assert the right answer rather than "some output".
* **Not ported:** Visualization and Coordinator (D-10: they did no real work) and Text Summarizer (D-09 still open) remain legacy-only; v1 selection rejects them with the reason.

### D-21 Event streaming and tracing — Accepted 2026-11-24
* **The database is the stream's source of truth.** The bus only says "run X committed new events"; each WebSocket then reads `execution_events` by `seq`. Pushing event objects at write time would announce events from transactions that later roll back, and would make reconnects lossy. With this design a client resumes from its last `seq` with no gaps or duplicates, and the stream equals the audit log exactly (tested).
* **In-process wake-ups (Part I).** The bus lives in the API process, like the runtime (D-04). The heartbeat (15 s) re-reads the database, so events written by another process would still arrive, just late. Part II can replace the bus with Postgres `LISTEN/NOTIFY` or Redis without changing the protocol.
* **OpenTelemetry SDK, owned provider.** The provider is held by `telemetry/otel.py` instead of the global one, so tests attach an in-memory exporter and the default (`none`) still exercises every span code path. Span attributes are only measured or computed values; model spans use the `gen_ai.*` semantic attributes. No auto-instrumentation packages were added (FastAPI/SQLAlchemy instrumentors would be new dependencies with little value at this scale).
* **New pinned dependencies:** `opentelemetry-api`, `opentelemetry-sdk`, `opentelemetry-exporter-otlp-proto-http` 1.34.1 (already present in the environment, previously undeclared).

### D-22 Dashboard implementation choices — Accepted 2026-11-24
* **Same-origin via proxy.** The Vite dev server (and the Stage 11 web container) proxies `/api` including WebSockets, so the browser never makes cross-origin calls and avoids the Windows `localhost` → IPv6 resolution delay seen in Stage 9. The dev server binds to `127.0.0.1` only. It previously used `host: true`, exposing it to the LAN, which matters because Vite 5's dev server has two published advisories. The fix is a Vite major upgrade, left as a separate, owner-approved step.
* **Exact, aged pins.** New packages are pinned exactly to versions published at least two weeks earlier. TypeScript stays on 5.9 rather than the new native 7.x line, and React Flow on 12.x rather than the 13.0 released that day.
* **No fabricated UI numbers.** Every figure comes from an API aggregate whose definition is shown (success rate, percentiles). A metric with no data shows "—", never 0% or 100%. Unknown cost is shown as "unknown".
* **Provenance is visual.** Computed content uses the accent colour; model-generated content (narrative, research, LLM plan rationale) uses a distinct purple, always with a label and the model name.
* **No extra libraries beyond D-11.** No chart library (simple CSS bars), no markdown renderer (the report is rendered from its structured fields; `report.md` is downloadable), no layout engine for the graph (columns by dependency depth), and no `@types/node` (`vite.config.ts` is excluded from the browser type-check).
* **Frontend testing is a gap.** Verification for Part I is `tsc --strict`, `vite build` and a scripted browser walkthrough against the real stack. An automated UI test runner (e.g. Vitest + Testing Library or Playwright) would need new dependencies and is proposed for Stage 11.
* **Legacy backend path kept, marked deprecated.** `/orchestrate`, the legacy engine, `SharedContext` and legacy discovery have no UI caller any more. Their responses carry `Deprecation: true` and a successor link. Deleting them needs the owner's approval (CLAUDE.md rule).

### D-23 Colour scheme: Sand (light) default, Charcoal (dark) option — Accepted 2026-11-24 (owner)
The owner compared four palettes on the live dashboard: Classic (original), Ocean, Charcoal and Sand. They chose the palette #EFE8DD / #76ABAE / #303841 / #FF5722 as **Sand** (light, default), with **Charcoal** (dark) available from a sidebar toggle.
* **Why light by default:** a report-like look suits a system whose output is an analysis report. Light themes also survive projectors (dark navy and charcoal wash out to grey) and print well as screenshots in the project report.
* **Contrast rule:** the palette's teal and orange measure only 2.1:1 and 2.6:1 on cream, so text uses darkened shades (#2F6D71, #B03A0A). The raw colours are kept for fills, bars and borders. Every text token was checked to be ≥ 4.5:1 in both themes.
* **Provenance colours stay separate:** model-generated content keeps a purple in both themes (#6F42B8 light, #C8AEF0 dark), distinct from the teal used for computed content.
* Classic (lowest contrast of the four, 3.98:1 muted text) and Ocean (hues too close, so status colours stood out less) were retired.

### D-24 Legacy execution path removed; run artifacts added — Accepted 2026-11-24 (owner)
The owner approved removing the pre-Stage-4 path. Removed: `/orchestrate` and every unversioned route except the health probes (moved to `api/health.py`), the legacy engine, the global `SharedContext` (cross-run corruption bug), legacy discovery (no eligibility filter), the in-memory registry and tracer, the legacy task graph and DTOs, and all `execute()` code in `initial_agents.py`, which held the fabricated values listed in D-10.
* **Agents kept:** Data Analyst (now `agents/data_analyst.py`) and the seven incident agents (now plain `BaseAgent` subclasses with unchanged ids, so attempt history and routing metrics carry over).
* **Agents retired:** Visualization and Coordinator, which never did real work (D-10). Their old database rows are reported as OFFLINE ("no implementation loaded").
* **Text Summarizer kept (D-09, option a):** it is rebuilt as a labelled LLM agent on the v1 runtime.
* **`FileTool` is now strict.** It no longer substitutes a sample dataset or "document text" for bad input; it raises an error. It also extracts text from PDFs supplied as base64.
* **Run artifacts:** a run takes up to 10 named text inputs (logs, specs, test reports, code, manifests, exports; 5 MB each, 20 MB in total). They are stored like datasets and linked from the run's options (no migration), and agents read them with `ctx.artifact(name)` / `ctx.source(default)`.
* `websockets` is now declared in `requirements.txt`. Uvicorn needs it to serve the stream endpoints; it had only been present in the development environment.

### D-25 Enterprise agent design — Accepted 2026-11-25 (owner request)
* **Workflows first.** The 15 agents were designed as the steps of workflows a software company actually runs (incident investigation, release readiness, delivery performance, cost and capacity, access review), not as a flat list (`docs/agents.md`).
* **Computation is deterministic; models only write.** Every finding comes from a tool with its method stated. Language models are used only for the postmortem narrative and document summaries; those outputs are labelled and checked (numbers traced to the facts; quotes matched verbatim against the source).
* **Aggregators never treat missing evidence as success.** The Release Gatekeeper reports a gate without evidence as "not evaluated", and its decision drops to GO-WITH-RISKS. Analysis steps feeding an aggregator are optional, so one bad input degrades the decision rather than blocking it.
* **No network lookups.** Vulnerability matching uses an advisory file supplied with the run; without one, the auditor says matching was not performed. Secrets are always masked in outputs.
* **Uniform outputs:** `summary`, a compact computed `findings` and the full `details`, so any agent's output can be referenced by aggregators and the planner.
* **Inputs found by name or by type.** An agent uses the artifact named in `source`; otherwise its conventional name; otherwise the single artifact of the right type. If several candidates match, it asks for an explicit name instead of guessing.
* **Synthetic ground truth.** Each workflow has a generated sample bundle with planted problems (`samples/generate_bundles.py`), so tests assert the right answer, not "some output". Advisory ids use a `DEMO-` prefix and credentials are fake.

### D-26 Frontend tooling: Vite 6.4.6, Vitest — Accepted 2026-11-25 (owner approved downloads)
Vite 5.4.21 → 6.4.6 clears all ten `npm audit` findings (dev server only, several Windows-specific); the React and Tailwind plugins already supported Vite 6. Vitest 5.1.0 + jsdom 31 + Testing Library 16 add automated dashboard tests (`npm test`). All pinned exactly, each published at least two weeks before installation.

### D-27 Packaging: three containers, same-origin proxy, migrations on start — Accepted 2026-11-25
* **The web container proxies the API.** nginx serves the built dashboard and forwards `/api` (including WebSocket upgrades) and `/health` to the API container, so the browser only ever talks to one origin. This matches the Vite dev proxy (D-22), so the code is identical in development and in Docker.
* **Migrations run at API start** (`alembic upgrade head` in the entrypoint) and the container refuses to start if they fail. The healthcheck uses `/health/ready` (database reachable, revision known), and the web container starts only after the API is healthy.
* **Local-first models.** The API uses the host's Ollama by default (`host.docker.internal`, with `host-gateway` mapped for Linux). An `ollama` service exists behind a compose profile, so nothing large is downloaded unless asked.
* **Pinned, aged base images** (the same versions the tests ran on: Python 3.12.10; Node 22.21.1 only for the build; nginx 1.28 stable). The API runs as a non-root user.
* **The smoke test is dependency-free** (Python standard library, including a minimal WebSocket client), so it runs on any machine that can reach the stack.
* **Lesson recorded:** the first container build failed because `packaging` was imported but undeclared; it had come into the development environment through another tool. Clean images are the real test of `requirements.txt`, and an import scan now confirms every third-party import is declared.

### D-28 API-key authentication design (implements D-12) — Accepted 2026-11-25
* **Keys come from `EAOS_API_KEYS`** as `label=key` pairs (at least 24 characters each). Only SHA-256 digests are held in memory, and a presented key is compared to every digest with `hmac.compare_digest`. The label becomes the principal: it is shown in the dashboard and stored on each run as `created_by`. `python -m app.core.auth` prints a new random key.
* **Off in development, mandatory in production.** With no keys, every request is the anonymous principal so local development and tests need no setup; settings refuse to load with `ENVIRONMENT=production` and no keys. `docker compose` sets production and fails fast if `.env` has no `EAOS_API_KEYS`.
* **Transport.** REST accepts `Authorization: Bearer <key>` or `X-API-Key`. Browsers cannot set headers on WebSockets, so the client offers the subprotocols `eaos.v1` and `eaos.key.<key>`; the server accepts `eaos.v1` (never echoing the key) and closes with 4401 on a bad key. Keys never go in URLs, so they never reach access logs. `/health/*` and `/api/v1/auth/status` stay public for probes and the sign-in screen.
* **Throttling counts only wrong keys.** After `AUTH_MAX_FAILURES` (10) wrong keys from one address within `AUTH_LOCKOUT_S` (60 s), further attempts get 429. A request with *no* key is refused but not counted. Lesson from Docker testing: a signed-out dashboard tab still polling had locked out the address.
* **Dashboard.** The key is kept in `sessionStorage` (per tab, cleared when the tab closes) rather than `localStorage`, which limits how long a stolen key stays in the browser. Any 401 or 4401 returns the user to the sign-in screen.
* **Not done (Part II):** roles or scopes (every key can do everything), key rotation without a restart, OIDC/SSO, and per-user audit beyond `created_by`. Behind nginx every request comes from the proxy's address, so the throttle is effectively global in the Docker stack; trusting `X-Forwarded-For` safely needs a configured proxy list.

### D-29 Evaluation: black-box harness, ground truth as checks, results committed — Accepted 2026-11-25
* **What it answers.** Whether the agents find the planted problems (and only those), whether the planners pick the right agents for differently worded requests, whether LLM-written plans also work end to end, whether faults surface instead of being papered over, and how long runs take. Method and limits: [evaluation.md](evaluation.md).
* **Black-box over HTTP, standard library only** (like the smoke test): it measures the deployed stack, including auth, planning, routing, runtime and persistence, and needs no test doubles.
* **Ground truth as code.** `evaluation/truth.py` restates each planted fact in `bundle.json` as a check. Tolerance bands come from the generator's parameters, never from an observed output. Where sampling noise can hide a planted effect (DORA on small samples), a reference check recomputes the metric straight from the raw file, so "the agent is wrong" and "this sample does not show the effect" are reported separately.
* **Unseen noise.** `generate_bundles.py --seed N` draws new background data around the same planted problems; seed 0 reproduces the committed bundles byte for byte (tested).
* **Provenance kept.** Model-generated text is measured (fact coverage, unsupported numbers, verified quotes) and reported apart from the computed pass/fail score.
* **Results are committed** (`evaluation/results/<timestamp>/results.json` + generated `report.md`) with the commit they were measured on, so any number quoted in the report can be traced to a run.
* **Not covered:** routing quality between competing agents (each capability has one agent in Part I), real-world data, and load or soak testing.

### D-30 Deterministic corrections to LLM plans, found by evaluation — Accepted 2026-11-25
The first evaluation run (D-29) showed two recurring faults in plans written by the local model:
* **Forgotten dependencies.** The model refers to another task's output (`input_refs`) but leaves that task out of `depends_on`; the one repair round often failed to fix it, so the whole plan was rejected. Now `draft_to_spec` adds the dependency an `input_ref` implies, and the compiler still rejects any cycle this creates.
* **Invented settings.** The model filled in agent parameters nobody asked for: once a boolean where a list was required (the run failed), once `privileged_roles = ["admin", "root"]` for an access review, which would have silently stopped checking people with other privileged roles such as `db-admin`. Now a literal input survives only if it is an artifact name or a value written in the objective; anything else is dropped, so the agent's documented default applies. The compiler also validates literal inputs against the agent's input schema, so a type error reaches the repair round instead of failing the run.
* **Two unambiguous slips are corrected** rather than sent back for repair: a whole task given where its results are meant (a task key as a value, or a ref without a field) becomes `<task>.findings`, the field every workflow passes downstream; and one string where the schema wants a list, or a numeric string where it wants a number, is converted.
Every correction is recorded in the planning attempt (`corrections`), so the plan shown to the user says what was changed. Before and after measurements: `docs/evaluation.md`.

### D-31 File-name inputs are declared and accept only supplied artifacts — Accepted 2026-11-25
* **Finding.** After D-30, the evaluation's remaining LLM failure was a plan that wired the cost task's text `summary` into the capacity planner's `source` input. Both are strings, so the type check passed, and the run failed at execution.
* **Decision.** Agents mark every input that takes the name of a run artifact with `x-eaos-artifact` in their input schema (`ARTIFACT` / `ARTIFACT_LIST` in `agents/common.py`): `source`, `sources`, `history_source`, `incidents` (DORA), `advisories`, `base`, `head`. The compiler rejects another task's output wired into such an input, and when the run's artifacts are known it rejects names that were not supplied. The LLM planner prompt lists these as file-name inputs. The rejection goes to the repair round; in `auto` mode a plan that still fails falls back to the rule planner.
* **Why a schema marker** rather than a list of input names in the compiler: the agent owns its contract (D-16), and remote agents (Part II) can declare the same marker. The marker is a JSON Schema extension keyword, so validators ignore it.

### D-32 Agent instances, Thompson-sampling selection, failover and fault injection — Accepted 2026-11-25
* **Problem.** Every capability had exactly one agent, so selection never had a choice and the learning in D-13 (reliability and latency from history) was never exercised.
* **Instances.** Every built-in agent runs as `AGENT_INSTANCES` instances (default 2): instance 1 keeps its key, instance *n* is `<key>-<n>`. They share the implementation but are separate registry entries with their own concurrency slots, health and attempt history, like replicas of a service. Every one of the 61 capabilities now has at least two candidates. Writing a genuinely different second implementation of each of 24 agents was out of scope; identical instances are honest about what they are, and differences between them come only from what actually happens to them at run time.
* **Selection learns by exploring.** The ranking's reliability feature can use the posterior mean (`greedy`, the previous behaviour) or one sample from each agent's Beta posterior (`thompson`, Thompson sampling, now the default). Greedy never tries an agent it ranks lower, so it cannot discover that an untried instance is better (the routing study shows it staying on a 150 ms slower instance forever); Thompson tries uncertain instances occasionally and converges on the one that succeeds. The strategy is a setting (`SELECTION_STRATEGY`), a per-run option and a preview option; each decision records which was used, plus the posterior mean and the value used.
* **Failover.** When an attempt fails with a retryable error and another eligible instance has not failed this task, the retry moves to it immediately (no backoff); the switch is recorded as a second selection decision and an `AGENT_SELECTED` event with `failover: true`.
* **Fault injection.** An operator can make one instance fail a share of its attempts and/or add latency (`PUT /api/v1/agents/{key}/fault`, dashboard *Agent* page). This is how the study and the demo create a difference between instances. Injected failures are real failed attempts of that instance, so routing reacts to them, but every one carries `"injected": true` and a "simulated fault" message, and the dashboard badges them; they are never reported as genuine agent failures. Faults live in memory and clear on restart.
* **Measured:** `evaluation/routing_study.py` (in-process, real runtime and PostgreSQL test database, emptied per repetition, seeded); results in `docs/evaluation.md`.

### D-33 Readable results and AI plain-language explanations — Accepted 2026-12-04 (owner request)
* **Problem.** Results were exact but read like engineering output: one terse summary line per task and raw JSON. The owner asked for output that anyone can understand.
* **Readable views (formatting only).** The run page shows each task's findings as labelled rows and lists (raw JSON kept under a collapsed "Raw output"), and *Download report* produces a Markdown report: computed results first, any AI text clearly marked. Two computed summaries were reworded because people (and the model) misread them: the release gate now says "Requirements not met: 'no failing tests', …", and the API guardian says a major bump is needed "but 1.4.0 -> 1.5.0 is only a minor bump".
* **AI explanation, beside the facts, on request.** *Explain this run in plain language* asks the local model for a headline, an overview, next steps and, per task, what was checked, found and why it matters. It sees only the computed summaries and findings, is told not to add facts, and every number it writes is checked against them (unverified ones are listed). Tasks it invents are dropped. The result is labelled model-generated and stored as a versioned run context entry; it never replaces a computed result. It is generated on demand (5-60 s on the local model) rather than in every run, so runs stay fast.
* **No AI severity labels.** A first version let the model label each step good / attention / problem; on real runs it labelled a critical vulnerability "good". Status shown next to each explanation is the computed task state instead.
* **Known limit.** The model can still misstate a fact using numbers that do exist in the facts (e.g. "2 critical vulnerabilities" for 1 critical and 1 high); the computed line beside it is authoritative.

### D-34 Declared input producers, and a stream that cannot lose late-committed events — Accepted 2026-12-04
* **Finding (demo rehearsal).** With the LLM planner, 2 of 3 production-incident runs failed: the plan had the right steps but passed no log/SLO findings to change correlation, so it failed and the postmortem was blocked.
* **Declared producers.** Inputs that take another step's findings declare which capability produces them (`x-eaos-from`, `findings_from()` in `agents/common.py`): the change correlator, postmortem writer and release gatekeeper. The LLM planner wires an empty such input to the only step in the plan with that capability (and adds the dependency), recording the correction; the compiler rejects findings wired from the wrong kind of step (e.g. code-quality findings into the gate's `tests`), which goes to the repair round. After the change: 5 of 5 LLM-planned incident runs succeeded and named D-1043.
* **Stream gap.** The smoke test sometimes failed its "streamed events equal the audit log" check right after an API restart. Cause: event sequence numbers are assigned at insert, but parallel transactions commit in any order, and a stream reading "seq > last" could skip an event that committed after a newer one. The stream now re-checks a window of 500 sequence numbers behind the newest event sent and sends anything not yet sent (late events can arrive slightly out of order; the dashboard keeps its log in sequence order and ignores duplicates). The audit log itself was always complete. Regression test reproduces the out-of-order commit.

### D-35 "Explain in plain language" on every page that shows processing — Accepted 2026-12-04 (owner request)
* Overview, Agents, Agent page, Workflow Builder (the previewed plan), Routing (a run's decisions and the preview), Context & report and Observability each have an *Explain … in plain language* button, as the run page does (D-33).
* One endpoint, `POST /api/v1/explain {topic, facts}`: the page sends the figures it already shows; the local model explains them for a non-engineer (headline, 2-6 points, a glossary of the page's terms). Labelled AI-written; numbers checked against the figures (including numbers in figure names, e.g. "last 24 hours"); not stored, because a page's figures change.
* Lesson from the first live test: with terse figure names (`p50_ms: 0.958`) the model wrote "958 milliseconds" and called runs "tasks" (the number check flagged it). Each page now sends self-describing figures with units (`median_time_of_a_successful_attempt: "0.958 ms"`), and the prompt tells the model to keep each number's meaning and unit.

### D-36 50 ready-made scenarios and typed requests read by the model — Accepted 2026-12-05 (owner request)
* **Problem.** The builder offered 6 scenarios (one per sample bundle), so a user could only try 6 requests without preparing their own files, and had to phrase objectives the way the planner expects.
* **Catalogue.** `samples/scenarios.json` (written by `samples/make_scenarios.py`) holds 50 scenarios in 8 groups. Each is an objective over existing synthetic data: a whole bundle, a subset of a bundle's files (e.g. only `app.log`, so only log analysis runs), a dataset CSV, or files from two bundles. No new data was created. 45 use the rule planner; 5 are marked AI-planned (`auto`), including 3 cross-domain requests the rule templates do not cover. `GET /api/v1/scenarios` lists them; `GET /api/v1/scenarios/{id}` returns the objective, files, dataset and planted ground truth.
* **Typed requests.** `POST /api/v1/scenarios/interpret {request}` gives the local model the catalogue and the user's words; it returns a scenario id (or null) and a restated objective with a one-sentence reason. Only ids in the catalogue are accepted (others are dropped and reported); the result is labelled model-generated, recorded in `llm_usage` (purpose `request_interpretation`), and the builder then plans with `auto`, so the plan still goes through the compiler, one repair and the rule fallback. Free text that matches nothing still produces an objective; the user supplies files.
* **Why match to the catalogue instead of letting the model pick files freely.** The model cannot invent data, and the user sees exactly which files will be used before planning. Uploading one's own files remains the way to work on real data.
* **Finding from the live check.** In one of two live runs the AI planner set the access reviewer's `as_of` date to the file name `iam_users.csv`, which the grounding check accepted (artifact names were allowed in any input), so the step failed. The planner now drops a file name put in an input declared as a plain string that is not a file input, and records the correction; the agent default applies.
* **Known limit (not fixed on presentation day).** In 1 of 3 live runs of s08 (incident, AI-planned) the model added an anomaly-detection step although the scenario has no dataset CSV; the plan passed validation and that step failed at run time (dependents blocked, as designed). The fix is for the dataset agents to declare that they need the run dataset and for `check_plan` to reject them when none is supplied, so the repair round or the rule fallback takes over.
* **Checked by** `backend/tests/test_scenarios.py` (catalogue integrity, endpoints, invented ids dropped), `ScenarioPicker.test.tsx`, and `scripts/check_scenarios.py`, which plans and runs every scenario on a live stack and sends sample typed requests.
