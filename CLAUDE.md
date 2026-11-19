# CLAUDE.md — EAOS (Enterprise Agent Orchestration System)

Final-year project: an agent orchestration control plane + runtime. Originally built in Google Antigravity ("Phase 1"); now being evolved, not rewritten. Read `docs/implementation-status.md` before changing anything — it records what is actually working vs. fabricated.

## Layout
- `backend/` — FastAPI app (`app/`), tests in `backend/tests/`. Python 3.12.
- `frontend/` — React 18 + Vite (currently JSX; migrating to TS + Tailwind).
- `docs/` — `architecture.md` (target), `implementation-status.md` (audit), `decisions.md` (ADRs), `roadmap.md`.
- `scratch/` — ad-hoc scripts, not tests.

## Commands
- Install backend deps: `pip install -r backend/requirements-dev.txt` (runtime pins in `requirements.txt`)
- Backend tests: `python -m pytest backend -q` from repo root, or `python -m pytest -q` inside `backend/` (config in `backend/pytest.ini`)
- Backend dev server: `cd backend && python -m uvicorn app.main:app --reload --port 8000`
- Frontend dev: `cd frontend && npm run dev` (http://localhost:5173)
- Frontend build: `cd frontend && npm run build`

## Conventions
- Logging: `from app.core.logging import get_logger`; never `print`. Settings: `from app.core.config import settings`.
- New domain types go in `contracts/`; raise `EAOSError(ErrorCode.X, ...)` for classified failures.

## Hard rules for this project
- No fabricated values: never hardcode confidences, rates, benchmarks, statuses or "parallel" claims. If a number is shown, it was computed or measured in this run.
- Label provenance: computed findings vs. LLM-generated interpretation must stay distinguishable in agent outputs and reports.
- No hardcoded task→agent mappings; routing goes through capability discovery + selection.
- Agents get inputs only via their task context; never scan other tasks' outputs for magic keys.
- LLM-generated plans are always validated by the DAG compiler before execution.
- Never mark a failed task as succeeded; failures propagate (dependents BLOCKED).
- Secrets only via environment / `.env` (git-ignored). App must run with no cloud key (local-only mode).
- Don't add frameworks without a recorded reason in `docs/decisions.md`.
- Don't delete existing features without the owner's approval; record removals in `docs/decisions.md`.
- Keep `docs/implementation-status.md` current when a module's status changes.

## Known traps in the current code (until fixed)
- `SharedContext` maps bare task IDs ("T1") globally → concurrent runs corrupt each other.
- `CapabilityDiscovery` has no eligibility filter; an unrelated agent is chosen when nothing matches.
- `FileTool.load_csv_data` silently substitutes a sample dataset for empty input.
- `runtime/engine.py` has an artificial `asyncio.sleep(0.4)` per task.
- `FinalResultView.jsx` reads outputs by fixed IDs T1–T6 and has hardcoded fallback text.
