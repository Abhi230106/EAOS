# EAOS Roadmap

_Drafted 2026-11-19 from the repository audit. Part I target: ~90% functional by **2026-12-10** (3 weeks). Part II: Dec 2026 – Mar 2027._

## Part I — schedule

| Stage | Dates | Deliverable | Done when |
|---|---|---|---|
| 0. Baseline | Nov 19–20 | git init + baseline commit, `.gitignore` (dist, caches, .env), pinned requirements, pytest config | Baseline tests green in CI-able command |
| 1. Contracts & layout | Nov 20–21 | `contracts/` (AgentContract, AgentResult, TaskSpec, PlanSpec, enums), package moves, pydantic-settings, structured logging | Existing tests pass after move |
| 2. Database foundation | Nov 21–24 | SQLAlchemy models, Alembic initial migration, repositories, compose `postgres` service | `alembic upgrade head` on empty DB; repo tests |
| 3. Registry & discovery | Nov 24–25 | DB-backed registry, contract validation on register, capability index, health status | API tests for register/list/get/health |
| 4. Runtime core | Nov 25–28 | Run manager, run-scoped context, 9-state lifecycle, bounded concurrency, retry/backoff/jitter, timeout, cancel, BLOCKED propagation, attempts + events persisted | Concurrency, failure, retry, timeout, cancel tests |
| 5. Selection | Nov 28–29 | Two-stage selector, history-derived metrics, persisted decisions, `/selection/preview` | No-match → task FAILED "no eligible agent"; explanation persisted |
| 6. Model gateway | Dec 1–2 | Ollama + cloud provider, JSON/Pydantic validation, health, usage rows | Works with no cloud key; mocked-provider tests |
| 7. Planner & compiler | Dec 2–3 | LLM planner, rule fallback, compiler validation + one repair attempt | Invalid plans rejected in tests |
| 8. Incident agents | Dec 3–5 | 8 agents on real computation; Research/Report narrative via gateway, labelled | End-to-end run on sample + 2 other CSVs |
| 9. WebSocket & telemetry | Dec 5 | Event stream, OTel spans (console/OTLP exporter) | UI receives live events |
| 10. Dashboard | Dec 5–9 | TS/Tailwind port; 9 screens on real APIs | Manual walkthrough with live run |
| 11. Docker & integration | Dec 9–10 | Dockerfiles, compose (api, web, postgres, optional ollama), smoke test script | `docker compose up` → full demo run |

Buffer is thin. If slipping, cut in this order: Workflow Builder editing (read-only view instead) → OTel export (keep structured logs) → second cloud adapter.

## Part II — outline

1. Distributed workers (Redis or Postgres `SKIP LOCKED` queue; worker heartbeats; resumable runs)
2. Advanced scheduling (priorities, fair share, per-tenant quotas, deadlines)
3. RBAC + tenant isolation (OIDC, row-level tenant scoping)
4. Governance & approvals (human-in-the-loop gates, policy engine rules, audit log)
5. MCP client integration in Tool Fabric
6. Remote agent interoperability (HTTP agent adapter, A2A-style agent cards)
7. Persistent memory (cross-run, pgvector)
8. Artifact management (object storage, lineage)
9. Advanced tracing (OTLP → Jaeger/Tempo, trace ↔ run linking)
10. Cost budgets (per-run / per-tenant limits enforced by gateway)
11. Evaluation & benchmarking (planner accuracy, selection quality, offline bandit study)
12. Hardening (rate limits, load tests, backup/restore, security review)
