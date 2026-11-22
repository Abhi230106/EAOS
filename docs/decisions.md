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

### D-13 Agent performance derived, not stored — Accepted 2026-11-19
Reliability/latency are computed from `task_attempts` (rolling window, Beta(2,2) prior) rather than mutable floats on the agent row, so they are auditable and survive restarts.

### D-14 Shared context = append-only versioned rows, serialised per key with an advisory lock — Accepted 2026-11-22
Each write adds `(run_id, key, version+1)`; nothing is overwritten, so the Context screen can show history and a failed task can't corrupt an earlier value. An optimistic retry-on-unique-violation approach was tried first and **failed under test** (4 concurrent writers exhausted 3 retries). It was replaced by `pg_advisory_xact_lock(hash(run, key))`, which serialises only writers of the same key, holds until the caller's transaction ends, and gives gap-free versions (verified with 10 concurrent writers).

### D-15 Registry split: implementations in process, declarations in PostgreSQL — Accepted 2026-11-22
Python agent code can't live in a database, so `AgentCatalog` holds loaded implementations and the `agents` table holds contracts, capabilities and health. Startup upserts every built-in contract (idempotent). A registered contract with no loaded implementation is stored **not executable / OFFLINE** with the reason, which is the honest state until HTTP/MCP agents (Part II) make API-registered agents runnable. This replaces the legacy `GenericCustomAgent` pattern for v1 (it executed nothing meaningful). Code-defined agents can only be enabled/disabled via the API, not edited or deleted, because the next restart would silently revert the change.
