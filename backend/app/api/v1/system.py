"""/api/v1 endpoints that feed the dashboard: overview aggregates, effective settings,
sample datasets, and an agent's recent attempts. Every number is a database aggregate."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.enums import TaskState
from app.core.config import settings
from app.core.errors import EAOSError, ErrorCode
from app.db.models import AgentRow, ExecutionEventRow, LLMUsageRow, RunRow, RunTaskRow, TaskAttemptRow
from app.db.repositories import AgentRepository
from app.db.session import database_status, get_session
from app.llm.gateway import LLMGateway, get_llm_gateway
from app.planning import scenarios
from app.registry.catalog import agent_catalog

router = APIRouter(tags=["system"])

_COUNTED = (TaskState.SUCCEEDED, TaskState.FAILED, TaskState.TIMED_OUT)


def _f(x) -> float | None:
    return round(float(x), 3) if x is not None else None


@router.get("/overview")
async def overview(session: AsyncSession = Depends(get_session)) -> dict:
    runs_by_state = dict((await session.execute(
        select(RunRow.state, func.count()).group_by(RunRow.state))).all())
    runs_24h = (await session.execute(select(func.count()).select_from(RunRow).where(
        RunRow.created_at >= func.now() - func.make_interval(0, 0, 0, 1)))).scalar_one()
    run_duration = (await session.execute(select(
        func.percentile_cont(0.5).within_group(func.extract("epoch", RunRow.finished_at - RunRow.started_at)),
        func.percentile_cont(0.95).within_group(func.extract("epoch", RunRow.finished_at - RunRow.started_at)),
    ).where(RunRow.finished_at.is_not(None), RunRow.started_at.is_not(None)))).one()

    attempts_by_state = dict((await session.execute(
        select(TaskAttemptRow.state, func.count()).group_by(TaskAttemptRow.state))).all())
    finished = sum(attempts_by_state.get(s, 0) for s in _COUNTED)
    latency = (await session.execute(select(
        func.percentile_cont(0.5).within_group(TaskAttemptRow.duration_ms),
        func.percentile_cont(0.95).within_group(TaskAttemptRow.duration_ms),
    ).where(TaskAttemptRow.state == TaskState.SUCCEEDED))).one()

    agents = (await session.execute(select(AgentRow))).scalars().all()
    by_status: dict[str, int] = {}
    for a in agents:
        by_status[a.status.value] = by_status.get(a.status.value, 0) + 1

    llm = (await session.execute(select(
        func.count(), func.count().filter(LLMUsageRow.succeeded.is_(False)),
        func.sum(LLMUsageRow.tokens_in), func.sum(LLMUsageRow.tokens_out),
        func.sum(LLMUsageRow.cost_usd), func.count().filter(LLMUsageRow.cost_usd.is_(None)),
    ))).one()
    last_seq = (await session.execute(select(func.max(ExecutionEventRow.seq)))).scalar_one()

    return {
        "runs": {"total": sum(runs_by_state.values()), "by_state": {k.value: v for k, v in runs_by_state.items()},
                 "last_24h": runs_24h, "duration_s_p50": _f(run_duration[0]), "duration_s_p95": _f(run_duration[1])},
        "attempts": {"total": sum(attempts_by_state.values()),
                     "by_state": {k.value: v for k, v in attempts_by_state.items()},
                     "success_rate": round(attempts_by_state.get(TaskState.SUCCEEDED, 0) / finished, 4) if finished else None,
                     "duration_ms_p50": _f(latency[0]), "duration_ms_p95": _f(latency[1])},
        "agents": {"total": len(agents), "by_status": by_status, "enabled": sum(1 for a in agents if a.enabled),
                   "executable": sum(1 for a in agents if agent_catalog.is_executable(a.agent_key)),
                   "runnable": sum(1 for a in agents if a.enabled and a.status.value != "OFFLINE"
                                   and agent_catalog.is_executable(a.agent_key))},
        "llm": {"calls": llm[0], "failed": llm[1], "tokens_in": llm[2], "tokens_out": llm[3],
                "cost_usd": _f(llm[4]), "calls_without_price": llm[5]},
        "events": {"last_seq": last_seq},
        "definitions": {
            "success_rate": "SUCCEEDED / (SUCCEEDED + FAILED + TIMED_OUT) over all task attempts",
            "duration_ms": "percentiles of successful attempt durations",
            "duration_s": "percentiles of finished run wall time (started -> finished)",
        },
    }


@router.get("/settings")
async def effective_settings(gateway: LLMGateway = Depends(get_llm_gateway)) -> dict:
    """Effective, non-secret configuration. Values are set via environment / backend/.env."""
    db = await database_status()
    cloud_key = settings.LLM_CLOUD_API_KEY is not None and bool(settings.LLM_CLOUD_API_KEY.get_secret_value())
    return {
        "environment": settings.ENVIRONMENT,
        "database": {"reachable": db["reachable"], "revision": db["revision"]},
        "selection": {"weights": {"capability": settings.WEIGHT_CAPABILITY, "reliability": settings.WEIGHT_RELIABILITY,
                                  "availability": settings.WEIGHT_AVAILABILITY,
                                  "performance": settings.WEIGHT_PERFORMANCE},
                      "history_window": settings.SELECTION_HISTORY_WINDOW,
                      "prior": {"alpha": settings.SELECTION_PRIOR_ALPHA, "beta": settings.SELECTION_PRIOR_BETA}},
        "llm": {"default_provider": gateway.default_provider, "timeout_s": settings.LLM_TIMEOUT_S,
                "max_attempts": settings.LLM_MAX_ATTEMPTS,
                "ollama": {"base_url": settings.OLLAMA_BASE_URL, "model": settings.OLLAMA_MODEL},
                "cloud": {"configured": cloud_key, "base_url": settings.LLM_CLOUD_BASE_URL,
                          "model": settings.LLM_CLOUD_MODEL}},
        "telemetry": {"otel_exporter": settings.OTEL_EXPORTER, "log_format": settings.LOG_FORMAT,
                      "log_level": settings.LOG_LEVEL},
        "cors_origins": settings.CORS_ORIGINS,
        "source": "environment variables / backend/.env (read-only here)",
    }


def _samples_dir() -> Path:
    return Path(settings.SAMPLES_DIR)


def _sample_files() -> dict[str, Path]:
    d = _samples_dir()
    return {p.name: p for p in sorted(d.glob("*.csv"))} if d.is_dir() else {}


@router.get("/samples")
async def list_samples() -> list[dict]:
    """Bundled synthetic demo datasets (see samples/README.md)."""
    out = []
    for name, path in _sample_files().items():
        text = path.read_text(encoding="utf-8")
        lines = text.strip().splitlines()
        out.append({"name": name, "size_bytes": path.stat().st_size, "rows": max(len(lines) - 1, 0),
                    "columns": lines[0].split(",") if lines else [], "synthetic": True})
    return out


@router.get("/samples/{name}")
async def get_sample(name: str) -> dict:
    files = _sample_files()  # only names from the listing: no path traversal
    if name not in files:
        raise EAOSError(ErrorCode.NOT_FOUND, f"sample '{name}' not found")
    return {"name": name, "csv": files[name].read_text(encoding="utf-8")}


def _bundles_dir() -> Path:
    return Path(settings.SAMPLES_DIR) / "bundles"


def _bundle_names() -> list[str]:
    d = _bundles_dir()
    return sorted(p.name for p in d.iterdir() if p.is_dir() and (p / "bundle.json").exists()) if d.is_dir() else []


@router.get("/sample-bundles")
async def list_bundles() -> list[dict]:
    """Synthetic workflow scenarios: a set of artifacts plus a suggested objective (see samples/README.md)."""
    out = []
    for name in _bundle_names():
        d = _bundles_dir() / name
        meta = json.loads((d / "bundle.json").read_text(encoding="utf-8"))
        files = sorted(p.name for p in d.iterdir() if p.is_file() and p.name != "bundle.json")
        out.append({"name": name, "title": meta.get("title"), "objective": meta.get("objective"),
                    "ground_truth": meta.get("ground_truth", []), "files": files, "synthetic": True})
    return out


@router.get("/sample-bundles/{name}")
async def get_bundle(name: str) -> dict:
    if name not in _bundle_names():  # only listed names: no path traversal
        raise EAOSError(ErrorCode.NOT_FOUND, f"sample bundle '{name}' not found")
    d = _bundles_dir() / name
    meta = json.loads((d / "bundle.json").read_text(encoding="utf-8"))
    files = {p.name: p.read_text(encoding="utf-8") for p in sorted(d.iterdir()) if p.is_file() and p.name != "bundle.json"}
    return {"name": name, **meta, "artifacts": files}


@router.get("/scenarios")
async def get_scenarios() -> list[dict]:
    """50 ready-made requests over the synthetic sample data (D-36)."""
    return scenarios.list_scenarios()


class InterpretRequest(BaseModel):
    request: str = Field(description="what the user needs, in their own words")


@router.post("/scenarios/interpret")
async def interpret(body: InterpretRequest, gateway: LLMGateway = Depends(get_llm_gateway)) -> dict:
    """Ask the local model to match a typed request to a scenario and restate it (model-generated, labelled)."""
    return await scenarios.interpret_request(body.request, gateway)


@router.get("/scenarios/{scenario_id}")
async def get_scenario(scenario_id: str) -> dict:
    """A scenario with its objective, the sample files it runs on and the planted ground truth."""
    return scenarios.load_scenario(scenario_id)


@router.get("/agents/{agent_key}/attempts")
async def agent_attempts(agent_key: str, limit: int = Query(20, ge=1, le=200),
                         session: AsyncSession = Depends(get_session)) -> list[dict]:
    row = await AgentRepository(session).require(agent_key)
    stmt = (select(TaskAttemptRow, RunTaskRow.task_key)
            .join(RunTaskRow, RunTaskRow.id == TaskAttemptRow.run_task_id)
            .where(TaskAttemptRow.agent_id == row.id)
            .order_by(TaskAttemptRow.started_at.desc()).limit(limit))
    return [{"run_id": str(a.run_id), "task_key": key, "attempt_no": a.attempt_no, "state": a.state.value,
             "started_at": a.started_at.isoformat(), "duration_ms": a.duration_ms,
             "error_code": (a.error or {}).get("code"), "injected": bool((a.error or {}).get("injected"))}
            for a, key in (await session.execute(stmt)).all()]
