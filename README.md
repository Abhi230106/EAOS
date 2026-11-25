# EAOS — Enterprise Agent Orchestration System

EAOS is a control plane and runtime for multi-agent workflows. You describe an objective and attach your files (logs, metrics exports, test reports, API specs, dependency manifests, source code, billing or IAM exports). EAOS then:

1. **Plans** the work as a task graph, either with a local LLM or with deterministic rules. Every plan is validated before it runs.
2. **Routes** each task to the best eligible agent instance, explaining the choice with a weighted score built from the agents' real history. Every agent runs as two instances; routing learns which one succeeds (Thompson sampling) and moves a failed attempt to the other instance (failover).
3. **Executes** the graph in parallel, with retries, timeouts, cancellation and failure propagation, and persists everything in PostgreSQL.
4. **Streams** every event live to the dashboard, and traces each run with OpenTelemetry.
5. **Reports** with provenance: computed facts and model-generated text are always labelled and kept apart.

It runs fully **local-only** (PostgreSQL + Ollama). A cloud LLM is optional.

## What it can do

24 agents, each running as two instances (48 in the registry; [`docs/agents.md`](docs/agents.md)), composed into workflows:

| Workflow | Agents | Example outcome on the bundled samples |
|---|---|---|
| **Production incident investigation** | Log Intelligence · SLO & Error Budget · Change Correlation · Postmortem Writer | finds the payments error burst, the SLO breach and the deploy 2 min before onset; drafts a postmortem |
| **Release readiness** | Change Risk · Test Reliability · Dependency & Vulnerability Auditor · Secret Scanner · Code Quality · API Contract Guardian → Release Gatekeeper | **NO-GO**: failing tests, critical/high vulnerabilities, leaked secrets, breaking API change with only a minor version bump |
| **Delivery performance** | DORA Metrics | deployment frequency, lead time, change failure rate (per service), time to restore |
| **Cost and capacity** | FinOps · Capacity Planner | spend anomaly, growth driver, idle untagged resource, days until the disk fills |
| **Access review** | Access Reviewer | dormant accounts, admin without MFA, separation-of-duties conflicts, terminated-but-active |
| **Data incident analysis** | Data Analyst · Anomaly Detection ‖ Statistics → Verification ‖ Research → Risk → Report | outliers confirmed by an independent method, ranked by severity, with a labelled narrative |
| **Document summary** | Text Summarizer | summary and key points; quotes verified word-for-word against the document |

Every number in a result is computed and states its method. Model output is labelled `model_generated`, and narrative numbers or quotes that can't be traced to the source are flagged.

## Quick start (Docker)

Requirements: Docker Desktop. Optional: [Ollama](https://ollama.com) running on the host with `qwen2.5:7b` (`ollama pull qwen2.5:7b`), for the LLM planner, research, postmortem narratives and summaries. Everything else works without it.

```bash
cp .env.example .env              # then put a key in EAOS_API_KEYS (see Authentication)
docker compose up -d --build
python scripts/smoke_test.py      # end-to-end check of the running stack (reads the key from .env)
```

If the dashboard says the API did not answer, `docker compose logs api` shows why (for example, the API key was not set).

Open **http://localhost:8080**, sign in with your API key, go to *Workflow Builder*, pick a *Scenario*, then *Preview plan* → *Run this plan*.

| Service | URL | Notes |
|---|---|---|
| Dashboard (nginx) | http://localhost:8080 | proxies `/api` (REST + WebSocket) to the API |
| API | http://localhost:8001/docs | OpenAPI docs; migrations run on start |
| PostgreSQL | localhost:5433 | user `eaos`, databases `eaos` and `eaos_test` (local credentials only) |

Configuration goes through environment variables (see [`backend/.env.example`](backend/.env.example)): for example `OLLAMA_MODEL`, an optional `LLM_CLOUD_API_KEY` / `LLM_CLOUD_MODEL` for any OpenAI-compatible provider, and `OTEL_EXPORTER=console|otlp`. To run Ollama in Docker instead of on the host: `docker compose --profile ollama up -d` with `OLLAMA_BASE_URL=http://ollama:11434`.

## Development

```bash
docker compose up -d postgres                       # database only
pip install -r backend/requirements-dev.txt
cd backend && python -m alembic upgrade head
python -m uvicorn app.main:app --reload --port 8000  # API
cd frontend && npm install && npm run dev            # dashboard on http://127.0.0.1:5173
```

Tests:

```bash
python -m pytest backend -q        # backend (database tests use eaos_test; skipped if Postgres is down)
cd frontend && npm test            # dashboard (Vitest + Testing Library)
cd frontend && npm run build       # strict type-check + production build
```

## Architecture

```
React + TypeScript dashboard ── REST /api/v1 + WebSocket stream ──┐
                                                                   ▼
FastAPI ─ registry (contracts, health) ─ planner (LLM → validate → repair → rule fallback)
        ─ selector (eligibility filter → weighted ranking on history-derived metrics)
        ─ runtime (asyncio DAG execution: retries, timeouts, cancel, BLOCKED propagation)
        ─ tools (statistics, logs/SLO, git/tests/DORA, security, FinOps) ─ model gateway (Ollama / cloud)
        ─ telemetry (commit-driven event bus, OpenTelemetry spans)
                                                                   ▼
                     PostgreSQL: agents, runs, tasks, attempts, routing decisions, events, context, usage
```

Details: [`docs/architecture.md`](docs/architecture.md). Design decisions with their reasons: [`docs/decisions.md`](docs/decisions.md). What is built and how it was verified: [`docs/implementation-status.md`](docs/implementation-status.md). Agent catalog: [`docs/agents.md`](docs/agents.md). Sample data and its planted ground truth: [`samples/README.md`](samples/README.md).

## Repository layout

```
backend/    FastAPI app (app/), Alembic migrations, tests, Dockerfile
frontend/   React + Vite + TypeScript + Tailwind dashboard, nginx config, Dockerfile
samples/    synthetic datasets and workflow bundles with planted ground truth (+ generators)
scripts/    smoke_test.py (end-to-end check of a running stack)
docs/       architecture, decisions (ADRs), implementation status, roadmap, agent catalog
docker/     PostgreSQL init scripts
```

## Evaluation

`python -m evaluation.run` measures the running stack: whether the agents find the problems planted in the sample bundles (on the committed data and on freshly generated noise), how accurately the rule and LLM planners choose agents for differently worded requests, whether LLM-planned runs work end to end, how faults surface, and how long runs take. Each run writes `evaluation/results/<timestamp>/report.md`. Method, limits and the latest results: [docs/evaluation.md](docs/evaluation.md).

## Demo: routing that learns

1. Open *Agents* → `agent-access-reviewer` → *Fault injection (simulated)*: set 70% failures, *Apply*.
2. In *Workflow Builder*, run the *Quarterly access review* scenario 10-20 times.
3. Watch each run's *Routing* tab: at first the experienced instance is still chosen and its failures fail over to `agent-access-reviewer-2` (the run still succeeds); after a few runs the routing moves to instance 2. The *Agents* page shows both instances' reliability changing. Injected failures are labelled *simulated*.
4. *Clear* the fault afterwards (faults also clear when the API restarts).

Measured version of this: `python -m evaluation.routing_study` (see [docs/evaluation.md](docs/evaluation.md#routing-study-d-32)).

## Authentication

The Docker stack runs with `ENVIRONMENT=production`, so the API refuses to start without API keys.

1. Generate a key: `python -c "import secrets; print(secrets.token_urlsafe(32))"` (any Python 3, nothing to install). The API refuses to start while `.env` still holds the example placeholder.
2. Put it in the root `.env` (git-ignored): `EAOS_API_KEYS=admin=<key>`. Several keys are comma-separated `label=key` pairs; the label is the name shown in the dashboard and recorded on each run as `created_by`.
3. Sign in at http://localhost:8080 with the key. The dashboard keeps it only for that browser tab.

API clients send `Authorization: Bearer <key>` (or `X-API-Key: <key>`). WebSocket clients offer the subprotocols `eaos.v1` and `eaos.key.<key>`. Ten wrong keys within a minute from one address get HTTP 429 for the rest of that minute. In local development (`uvicorn` with no `EAOS_API_KEYS`) authentication is off. Design notes: [D-28](docs/decisions.md).

## Known limitations (Part I)

* Runs execute in the API process. A run interrupted by a restart is marked FAILED and is not resumed; distributed workers are Part II.
* Agents run in-process. Contracts registered through the API without code are stored but not executable (HTTP/MCP agents are Part II).
* Authentication is API keys with a single role: every key can do everything. There is no SSO, and the stack serves plain HTTP, so put TLS in front of it before exposing it beyond a trusted network.
* Vulnerability matching uses an advisory file you supply; EAOS makes no network lookups.
* Model-written text (narratives, summaries, research notes) can misstate facts. It is always labelled, and checked where possible, but never treated as computed truth.
