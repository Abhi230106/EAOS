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
- `docker-compose.yml` — Postgres (Stage 2); api/web services come in Stage 11.
- `frontend/` — React 18 + Vite + TypeScript (strict) + Tailwind v4. `src/lib/` (typed `api.ts`, `stream.ts` WebSocket hook, `types.ts`), `src/components/` (ui kit, `Dag` on React Flow, `EventLog`, `Layout`), `src/pages/` (9 screens). Talks only to `/api/v1` through the Vite proxy.
- `docs/` — `architecture.md` (target), `implementation-status.md` (audit), `decisions.md` (ADRs), `roadmap.md`.
- `scratch/` — ad-hoc scripts, not tests.

## Commands
- Database: `docker compose up -d postgres` (repo root; Postgres 17 on host port 5433, dbs `eaos` + `eaos_test`), then `cd backend && python -m alembic upgrade head`
- New migration: `cd backend && python -m alembic revision --autogenerate -m "..."`, review it, then `python -m alembic check` must report no drift
- Install backend deps: `pip install -r backend/requirements-dev.txt` (runtime pins in `requirements.txt`)
- Backend tests: `python -m pytest backend -q` from repo root, or `python -m pytest -q` inside `backend/` (config in `backend/pytest.ini`). `db`-marked tests use `eaos_test`, rebuild the schema via Alembic each session, and skip if Postgres is down
- Backend dev server: `cd backend && python -m uvicorn app.main:app --reload --port 8000`
- Frontend dev: `cd frontend && npm run dev` (http://127.0.0.1:5173; proxies `/api` to the API on 127.0.0.1:8000, override with `EAOS_API_URL`)
- Frontend type-check / build: `cd frontend && npm run typecheck` / `npm run build` (runs `tsc` first)

## Conventions
- Docker CLI may be missing from older shells' PATH; it lives in `C:\Program Files\Docker\Docker\resources\bin`.
- When editing docs from Python on Windows, pass `encoding="utf-8"` to `read_text`/`write_text` (the default is cp1252, so non-ASCII search strings silently fail to match).
- Logging: `from app.core.logging import get_logger`; never `print`. Settings: `from app.core.config import settings`.
- New agents: subclass `BaseAgent`, declare `permitted_tools` truthfully, add to `agents/builtin.py`. Errors in v1 handlers: raise `EAOSError`; the handler maps codes to HTTP status.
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

## Known traps in the current code (until fixed)
- Legacy `SharedContext` maps bare task IDs ("T1") globally → concurrent `/orchestrate` runs corrupt each other. The v1 runtime (`/api/v1/runs`, `runtime/run_manager.py`) does not use it.
- Legacy `selection/discovery.py` (used by `/orchestrate`) has no eligibility filter; an unrelated agent is chosen when nothing matches. v1 uses `selection/selector.py` (eligibility filter + weighted ranking over history-derived metrics from `selection/metrics.py`). The legacy agents' seeded `reliability`/`performance` floats are not used by v1.
- Two registries coexist until Stage 10: legacy in-memory `agent_registry` (legacy routes/engine) and DB-backed `/api/v1` via `agent_catalog`. Built-ins come from `app/agents/builtin.py` for both.
- `FileTool.load_csv_data` silently substitutes a sample dataset for empty input.
- Legacy `runtime/engine.py` has an artificial `asyncio.sleep(0.4)` per task.
- v1 agents: Data Analyst (`initial_agents.py`) and the incident agents in `agents/incident.py` (subclasses of the legacy classes; same ids). Visualization, Coordinator and Text Summarizer are legacy-only. A v1 agent implements `run(ctx) -> AgentResult`, reads inputs only from `ctx.inputs`/`ctx.dataset_csv`, uses tools only via `ctx.tools.call`, calls models only via `ctx.generate(...)`, returns `summary` + `findings`, and sets `findings_kind` truthfully.
- `samples/` holds synthetic datasets with injected ground truth (`samples/generate.py`); end-to-end tests assert against it.
- Legacy unversioned routes (`/agents`, `/orchestrate`, …) still exist, marked `Deprecation: true`; no UI uses them. Removal awaits owner approval.
- `README.md` still describes the original Antigravity build; it is rewritten with the Stage 11 Docker instructions.
- Frontend UI conventions: show provenance with `KindBadge`; computed = accent colour, model-generated = `text-model`; never display a number the API did not return. Use theme tokens only (`bg-surface`, `text-fg-2`, …), never hex values: they are defined in `src/index.css` for Sand (default) and Charcoal (`data-theme="charcoal"`), and any new text colour must stay ≥ 4.5:1 in both (D-23).
