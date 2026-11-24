# CLAUDE.md — EAOS (Enterprise Agent Orchestration System)

Final-year project: an agent orchestration control plane + runtime. Originally built in Google Antigravity ("Phase 1"); now being evolved, not rewritten. Read `docs/implementation-status.md` before changing anything — it records what is actually working vs. fabricated.

## Layout
- `backend/` — FastAPI app (`app/`), tests in `backend/tests/`, Alembic in `backend/migrations/`. Python 3.12.
  - `core/` settings (pydantic-settings, `.env`), logging (`get_logger`, `bind_log_context`), error codes
  - `contracts/` `agent.py` (AgentContract, AgentResult), `plan.py` (TaskSpec, PlanSpec), `enums.py` (TaskState etc.), `workflow.py` (legacy Task/Workflow DTOs still used by the engine)
  - `db/` `base.py` (naming convention, UUID/timestamptz helpers), `session.py` (engine, `get_session`, `database_status`), `models/` (13 tables), `repositories/` (`AgentRepository`, `RunRepository`: they flush, callers commit)
  - `telemetry/` `bus.py` (commit-driven event notifications), `otel.py` (`otel.tracer()`; spans per run/task/attempt/LLM), legacy `tracer.py`
  - `llm/` model gateway (`get_llm_gateway()`; Ollama + optional OpenAI-compatible cloud; every call recorded in `llm_usage`). LLM output is always labelled `model_generated`
  - `registry/`, `selection/`, `planning/` (RulePlanner), `compiler/` (TaskGraph), `runtime/` (engine), `context/`, `telemetry/` (tracer), `tools/`, `agents/`, `api/`
- `docker-compose.yml` — postgres, api (backend/Dockerfile), web (frontend/Dockerfile: Vite build served by nginx, proxies /api incl. WebSockets), optional `ollama` profile. `scripts/smoke_test.py` checks a running stack.
- `frontend/` — React 18 + Vite + TypeScript (strict) + Tailwind v4. `src/lib/` (typed `api.ts`, `stream.ts` WebSocket hook, `types.ts`), `src/components/` (ui kit, `Dag` on React Flow, `EventLog`, `Layout`), `src/pages/` (9 screens). Talks only to `/api/v1` through the Vite proxy.
- `evaluation/` — black-box evaluation harness (stdlib HTTP client): `truth.py` (planted facts as checks), `cases.py` (planner rewordings, fault cases), `run.py`, `report.py`; results in `evaluation/results/<timestamp>/`.
- `docs/` — `evaluation.md` (method + results), `architecture.md` (target), `implementation-status.md` (audit), `decisions.md` (ADRs), `roadmap.md`.
- `scratch/` — ad-hoc scripts, not tests.

## Commands
- Full stack: `docker compose up -d --build` (postgres + api on :8001 + web on :8080), then `python scripts/smoke_test.py`
- Database: `docker compose up -d postgres` (repo root; Postgres 17 on host port 5433, dbs `eaos` + `eaos_test`), then `cd backend && python -m alembic upgrade head`
- New migration: `cd backend && python -m alembic revision --autogenerate -m "..."`, review it, then `python -m alembic check` must report no drift
- Install backend deps: `pip install -r backend/requirements-dev.txt` (runtime pins in `requirements.txt`)
- Backend tests: `python -m pytest backend -q` from repo root, or `python -m pytest -q` inside `backend/` (config in `backend/pytest.ini`). `db`-marked tests use `eaos_test`, rebuild the schema via Alembic each session, and skip if Postgres is down
- Backend dev server: `cd backend && python -m uvicorn app.main:app --reload --port 8000`
- Frontend dev: `cd frontend && npm run dev` (http://127.0.0.1:5173; proxies `/api` to the API on 127.0.0.1:8000, override with `EAOS_API_URL`)
- Frontend type-check / build: `cd frontend && npm run typecheck` / `npm run build` (runs `tsc` first)
- Frontend tests: `cd frontend && npm test` (Vitest + Testing Library, jsdom)
- Evaluation: `python -m evaluation.run` against a running stack (see `docs/evaluation.md`; `--seeds 2 --no-llm` for a quick pass); harness tests `python -m pytest evaluation -q`
- Sample data: `python samples/generate.py` (incident CSVs) and `python samples/generate_bundles.py` (workflow bundles with planted ground truth)

## Conventions
- Docker CLI may be missing from older shells' PATH; it lives in `C:\Program Files\Docker\Docker\resources\bin`.
- When editing docs from Python on Windows, pass `encoding="utf-8"` to `read_text`/`write_text` (the default is cp1252, so non-ASCII search strings silently fail to match).
- Logging: `from app.core.logging import get_logger`; never `print`. Settings: `from app.core.config import settings`.
- New agents: subclass `BaseAgent`, declare `permitted_tools` truthfully, add to `agents/builtin.py`. Errors in v1 handlers: raise `EAOSError`; the handler maps codes to HTTP status.
- Auth (D-28): new `/api/v1` routers are mounted with `dependencies=[Depends(require_principal)]` in `main.py`; WebSocket handlers call `_accept` in `api/v1/stream.py`. Only `/health/*` and `/api/v1/auth/status` are public. Never put keys in URLs or logs.
- Routing (D-32): every built-in agent has `AGENT_INSTANCES` instances (`<key>`, `<key>-2`); default strategy `thompson` is random, so tests that assert which agent ran must pass `selection_strategy="greedy"` (run option) or accept either instance. Fault injection (`runtime/faults.py`) must keep labelling injected failures (`"injected": true`).
- New domain types go in `contracts/`; raise `EAOSError(ErrorCode.X, ...)` for classified failures.

## Hard rules for this project
- No fabricated values: never hardcode confidences, rates, benchmarks, statuses or "parallel" claims. If a number is shown, it was computed or measured in this run.
- Label provenance: computed findings vs. LLM-generated interpretation must stay distinguishable in agent outputs and reports.
- No hardcoded task→agent mappings; routing goes through capability discovery + selection.
- Agents get inputs only via their task context; never scan other tasks' outputs for magic keys.
- LLM-generated plans are always validated by the DAG compiler before execution (`compiler/plan_compiler.check_plan`; one repair, then rule fallback — `planning/llm_planner.py`). New agents must declare real `input_schema`/`output_schema` properties: the compiler and the planner prompt rely on them.
- Never mark a failed task as succeeded; failures propagate (dependents BLOCKED).
- Secrets only via environment / `.env` (git-ignored). App must run with no cloud key (local-only mode).
- Don't add frameworks without a recorded reason in `docs/decisions.md`.
- Don't delete existing features without the owner's approval; record removals in `docs/decisions.md`.
- Keep `docs/implementation-status.md` current when a module's status changes.
- Evaluation numbers quoted anywhere must come from a committed `evaluation/results/*/results.json`; when a bundle's planted facts change, update `evaluation/truth.py` in the same commit. Never widen a tolerance to make a failing check pass without recording why.

## Conventions and known gaps
- Agents live in `app/agents/` (one module per domain) and are listed in `agents/builtin.py`. An agent implements `run(ctx) -> AgentResult`, reads inputs only from `ctx.inputs` and run artifacts (`ctx.artifact(name)` / `ctx.source(default)`), uses tools only via `ctx.tools.call`, calls models only via `ctx.generate(...)`, returns `summary` + `findings`, sets `findings_kind` truthfully, and declares real `input_schema`/`output_schema` properties.
- `samples/` holds synthetic datasets with injected ground truth (`samples/generate.py`); end-to-end tests assert against it.
- Frontend UI conventions: show provenance with `KindBadge`; computed = accent colour, model-generated = `text-model`; never display a number the API did not return. Use theme tokens only (`bg-surface`, `text-fg-2`, …), never hex values: they are defined in `src/index.css` for Sand (default) and Charcoal (`data-theme="charcoal"`), and any new text colour must stay ≥ 4.5:1 in both (D-23).
