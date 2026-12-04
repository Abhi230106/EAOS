"""Ready-made scenarios (D-36): 50 requests over the synthetic sample data, plus an AI reader for typed requests.

The catalogue (samples/scenarios.json, written by samples/make_scenarios.py) is data: each entry is an objective and
the sample files it runs on. ``interpret_request`` asks the model to match a free-text request to one catalogue entry
and restate it as a clear objective. The model may only pick an id from the catalogue; anything else becomes "no
match". Its output is labelled ``model_generated``; the plan built from it is still validated by the compiler.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.errors import EAOSError, ErrorCode
from app.llm.gateway import LLMGateway

MAX_REQUEST_CHARS = 2000


def _samples() -> Path:
    return Path(settings.SAMPLES_DIR)


@lru_cache(maxsize=4)
def _load(path: str) -> tuple[dict[str, Any], ...]:
    return tuple(json.loads(Path(path).read_text(encoding="utf-8")))


def catalogue() -> list[dict[str, Any]]:
    path = _samples() / "scenarios.json"
    return list(_load(str(path))) if path.is_file() else []


def _bundles(entry: dict[str, Any]) -> list[str]:
    b = entry.get("bundle")
    return [] if b is None else [b] if isinstance(b, str) else list(b)


def list_scenarios() -> list[dict[str, Any]]:
    return [{k: e[k] for k in ("id", "category", "title", "objective", "planner")}
            | {"bundles": _bundles(e), "dataset": e.get("dataset")} for e in catalogue()]


def load_scenario(scenario_id: str) -> dict[str, Any]:
    entry = next((e for e in catalogue() if e["id"] == scenario_id), None)
    if entry is None:
        raise EAOSError(ErrorCode.NOT_FOUND, f"scenario '{scenario_id}' not found")
    artifacts: dict[str, str] = {}
    ground_truth: list[Any] = []
    wanted = set(entry["files"]) if entry.get("files") else None
    for name in _bundles(entry):
        d = _samples() / "bundles" / name
        meta = json.loads((d / "bundle.json").read_text(encoding="utf-8"))
        ground_truth += meta.get("ground_truth", [])
        for p in sorted(d.iterdir()):
            if p.is_file() and p.name != "bundle.json" and (wanted is None or p.name in wanted):
                artifacts[p.name] = p.read_text(encoding="utf-8")
    dataset_csv = (_samples() / entry["dataset"]).read_text(encoding="utf-8") if entry.get("dataset") else None
    return {**{k: entry[k] for k in ("id", "category", "title", "objective", "planner")},
            "bundles": _bundles(entry), "dataset": entry.get("dataset"), "artifacts": artifacts,
            "dataset_csv": dataset_csv, "ground_truth": ground_truth, "synthetic": True}


class RequestInterpretation(BaseModel):
    scenario_id: str | None = Field(description="id of the best matching scenario, or null if none fits")
    objective: str = Field(min_length=3, description="the request restated as one clear objective")
    reason: str = Field(description="one sentence: why this scenario fits, or why none does")


def interpret_messages(request: str, entries: list[dict[str, Any]]) -> list[dict[str, str]]:
    lines = "\n".join(f"{e['id']}: [{e['category']}] {e['title']} -- {e['objective']}" for e in entries)
    system = (
        "You help a user of an engineering operations tool. The user typed a request in their own words. "
        "Pick the ONE scenario from the list below whose data and purpose best fit the request, and restate the "
        "request as one clear, specific objective (keep what the user asked for; do not add tasks they did not ask "
        "for). If no scenario fits, set scenario_id to null and say why in reason. Only use ids from the list.\n"
        "Return JSON: {\"scenario_id\": \"sNN\" or null, \"objective\": \"...\", \"reason\": \"...\"}\n\n"
        "Scenarios:\n" + lines)
    return [{"role": "system", "content": system}, {"role": "user", "content": request}]


async def interpret_request(request: str, gateway: LLMGateway) -> dict[str, Any]:
    request = request.strip()
    if not request:
        raise EAOSError(ErrorCode.INVALID_INPUT, "request is empty")
    if len(request) > MAX_REQUEST_CHARS:
        raise EAOSError(ErrorCode.INVALID_INPUT, f"request is longer than {MAX_REQUEST_CHARS} characters")
    entries = catalogue()
    result = await gateway.generate(interpret_messages(request, entries), schema=RequestInterpretation,
                                    purpose="request_interpretation", temperature=0.0)
    out: RequestInterpretation = result.parsed
    ids = {e["id"]: e for e in entries}
    rejected = out.scenario_id if out.scenario_id and out.scenario_id not in ids else None
    sid = out.scenario_id if out.scenario_id in ids else None
    return {"findings_kind": "model_generated", "request": request, "scenario_id": sid,
            "scenario_title": ids[sid]["title"] if sid else None, "objective": out.objective.strip(),
            "reason": out.reason.strip(), "rejected_scenario_id": rejected, "model": result.model,
            "latency_ms": result.latency_ms, "generated_at": datetime.now(timezone.utc).isoformat(),
            "disclaimer": ("Matched and reworded by an AI model. Check the objective before running; the plan built "
                           "from it is still validated before anything executes.")}
