"""LLM planner with mandatory validation and rule fallback (D-07).

Flow for ``planner="auto"``:
1. Ask the model (through the gateway) for a ``PlanDraft`` that uses only the
   capabilities of agents that can run right now.
2. Convert it to ``PlanSpec`` and run the compiler's semantic checks
   (``check_plan``): cycles, unknown capabilities, no runnable agent, refs to
   output fields that don't exist.
3. If anything is wrong, send the issues back once for repair.
4. Still wrong, or the model is unreachable -> fall back to the rule planner,
   and record why.

``planner="llm"`` does the same but raises INVALID_PLAN / PROVIDER_UNAVAILABLE
instead of falling back. ``planner="rule"`` skips the model. Rule plans are
not rejected for issues (the runtime fails unroutable tasks visibly); their
issues are returned as warnings so the caller can see them before running.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from app.compiler.plan_compiler import CapabilityView, check_plan
from app.contracts.plan import InputRef, PlanSpec, TaskSpec
from app.core.errors import EAOSError, ErrorCode
from app.core.logging import get_logger
from app.llm.gateway import LLMGateway
from app.planning.rule_planner import rule_planner
from app.telemetry import otel

logger = get_logger(__name__)

PlannerMode = Literal["auto", "llm", "rule"]
MAX_TASKS = 12


class DraftTask(BaseModel):
    key: str = Field(description="unique snake_case identifier")
    title: str
    description: str = ""
    required_capabilities: list[str]
    depends_on: list[str] = Field(default_factory=list)
    input_refs: dict[str, str] = Field(default_factory=dict,
                                       description="input name -> '<upstream_key>.<output_field>'")
    input_values: dict[str, Any] = Field(default_factory=dict,
                                         description="input name -> literal value, e.g. an artifact file name")
    optional: bool = False


class PlanDraft(BaseModel):
    """What the model must return (validated by the gateway, then by the compiler)."""

    rationale: str = Field(description="one or two sentences on why this decomposition")
    tasks: list[DraftTask] = Field(min_length=1, max_length=MAX_TASKS)


@dataclass
class PlanningOutcome:
    plan: PlanSpec
    planner_requested: str
    planner_used: str  # "llm" | "rule"
    fallback_reason: str | None = None
    warnings: list[str] = field(default_factory=list)  # issues in the returned plan (rule plans only)
    attempts: list[dict[str, Any]] = field(default_factory=list)  # one per LLM call round

    def summary(self) -> dict[str, Any]:
        return {"planner_requested": self.planner_requested, "planner_used": self.planner_used,
                "fallback_reason": self.fallback_reason, "warnings": self.warnings, "attempts": self.attempts,
                "rationale_kind": "model_generated" if self.planner_used == "llm" else "rule"}


def describe_dataset(dataset_csv: str | None) -> str:
    """Computed facts about the dataset for the prompt (never the rows themselves)."""
    if not dataset_csv or not dataset_csv.strip():
        return "No dataset was provided."
    rows = list(csv.reader(io.StringIO(dataset_csv.strip())))
    if not rows:
        return "The dataset is empty."
    header, body = [c.strip() for c in rows[0]], rows[1:]
    numeric = []
    for i, col in enumerate(header):
        vals = [r[i].strip() for r in body if i < len(r) and r[i].strip()]
        try:
            [float(v) for v in vals]
            if vals:
                numeric.append(col)
        except ValueError:
            pass
    return (f"CSV dataset with {len(body)} rows and {len(header)} columns: {header}. "
            f"Numeric columns: {numeric}.")


def _agents_block(view: CapabilityView) -> str:
    lines = []
    for a in view.runnable_agents:
        outputs = sorted(a.output_fields) if a.output_fields is not None else "not declared"
        inputs = sorted(a.input_fields) if a.input_fields is not None else "not declared"
        lines.append(f"- agent '{a.agent_key}', capabilities {sorted(a.capabilities)}: {a.description} "
                     f"Accepts inputs: {inputs}. Outputs: {outputs}.")
    return "\n".join(lines)


def describe_artifacts(artifacts: dict[str, str] | None) -> str:
    if not artifacts:
        return "No named artifacts."
    lines = []
    for name, text in artifacts.items():
        first = text.strip().splitlines()[0][:100] if text.strip() else ""
        lines.append(f"- {name} ({len(text.encode('utf-8'))} bytes; first line: {first!r})")
    return "\n".join(lines)


def build_messages(objective: str, dataset_csv: str | None, view: CapabilityView,
                   artifacts: dict[str, str] | None = None) -> list[dict[str, str]]:
    system = (
        "You are the planner of an agent orchestration system. Decompose the objective into a small "
        "directed acyclic graph of tasks that the available agents can execute.\n"
        "Rules:\n"
        "1. Use ONLY capabilities listed under 'Available agents'. Each task's required_capabilities must "
        "all belong to one agent. Do not invent capabilities.\n"
        "2. key: unique snake_case. depends_on: keys of tasks that must finish first. No cycles.\n"
        "3. Tasks that do not need each other's results must NOT depend on each other, so they can run "
        "in parallel.\n"
        "4. input_refs (optional): input name -> '<upstream_key>.<output_field>'. The input name must be one "
        "the consuming agent Accepts, the upstream task must be in depends_on, and output_field must be one "
        "of the upstream agent's Outputs (a top-level field). Agents read the run's dataset themselves, so "
        "do not pass it as an input. If an agent Accepts 'source', 'sources', 'base' or 'head', you may pass "
        "artifact file names from 'Artifacts' through input_values (e.g. {\"source\": \"app.log\"}).\n"
        "5. A task's title and description must describe what its agent actually does (see the agent "
        "descriptions). Never name a task after work its agent cannot do. Do not give one agent several "
        "tasks that repeat the same work.\n"
        f"6. At most {MAX_TASKS} tasks; use the fewest tasks that achieve the objective. If part of the "
        "objective cannot be done by any listed agent, leave that part out of the plan and state in "
        "rationale exactly which parts were left out and why."
    )
    user = (f"Objective: {objective}\n\nDataset: {describe_dataset(dataset_csv)}\n\n"
            f"Artifacts:\n{describe_artifacts(artifacts)}\n\n"
            f"Available agents:\n{_agents_block(view)}")
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def draft_to_spec(objective: str, draft: PlanDraft, model: str) -> PlanSpec:
    tasks = [TaskSpec(key=t.key, title=t.title, description=t.description,
                      required_capabilities=t.required_capabilities, depends_on=t.depends_on,
                      inputs={**t.input_values, **{name: InputRef(ref=ref) for name, ref in t.input_refs.items()}},
                      optional=t.optional)
             for t in draft.tasks]
    return PlanSpec(objective=objective, tasks=tasks, planner="llm", model=model, rationale=draft.rationale)


def _validation_issues(exc: ValidationError) -> list[str]:
    return [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()]


class LLMPlanner:
    def __init__(self, gateway: LLMGateway, *, max_rounds: int = 2):
        self.gateway = gateway
        self.max_rounds = max_rounds  # first attempt + one repair

    async def plan(self, objective: str, dataset_csv: str | None, view: CapabilityView,
                   attempts: list[dict[str, Any]], artifacts: dict[str, str] | None = None) -> PlanSpec:
        """Return a plan with no issues, or raise INVALID_PLAN / the gateway's error."""
        if not view.runnable_agents:
            raise EAOSError(ErrorCode.INVALID_PLAN, "no runnable agents are registered", retryable=False)
        messages = build_messages(objective, dataset_csv, view, artifacts)
        issues: list[str] = []
        for round_no in range(1, self.max_rounds + 1):
            result = await self.gateway.generate(messages, schema=PlanDraft, purpose="planning", temperature=0.1)
            record = {"round": round_no, "provider": result.provider, "model": result.model,
                      "gateway_calls": result.attempts, "tokens_in": result.tokens_in,
                      "tokens_out": result.tokens_out, "latency_ms": result.latency_ms}
            try:
                spec = draft_to_spec(objective, result.parsed, result.model)
                issues = check_plan(spec, view)
            except ValidationError as exc:
                spec, issues = None, _validation_issues(exc)
            record["issues"] = issues
            attempts.append(record)
            if not issues and spec is not None:
                return spec
            messages = messages + [
                {"role": "assistant", "content": result.text},
                {"role": "user", "content": "The plan is invalid:\n- " + "\n- ".join(issues)
                                            + "\nReturn a corrected plan as JSON."},
            ]
        raise EAOSError(ErrorCode.INVALID_PLAN, "LLM plan still invalid after repair: " + "; ".join(issues),
                        retryable=False)


async def plan_objective(objective: str, dataset_csv: str | None, *, mode: PlannerMode, view: CapabilityView,
                         gateway: LLMGateway | None, artifacts: dict[str, str] | None = None) -> PlanningOutcome:
    with otel.tracer().start_as_current_span("eaos.plan", attributes={"eaos.planner_requested": mode}) as span:
        outcome = await _plan_objective(objective, dataset_csv, mode=mode, view=view, gateway=gateway,
                                        artifacts=artifacts)
        span.set_attributes({"eaos.planner_used": outcome.planner_used, "eaos.rounds": len(outcome.attempts),
                             "eaos.tasks": len(outcome.plan.tasks), "eaos.warnings": len(outcome.warnings),
                             "eaos.fallback": outcome.fallback_reason is not None})
        return outcome


async def _plan_objective(objective: str, dataset_csv: str | None, *, mode: PlannerMode, view: CapabilityView,
                          gateway: LLMGateway | None, artifacts: dict[str, str] | None = None) -> PlanningOutcome:
    attempts: list[dict[str, Any]] = []
    if mode in ("auto", "llm"):
        try:
            if gateway is None:
                raise EAOSError(ErrorCode.PROVIDER_UNAVAILABLE, "no model gateway configured", retryable=False)
            spec = await LLMPlanner(gateway).plan(objective, dataset_csv, view, attempts, artifacts)
            return PlanningOutcome(spec, mode, "llm", attempts=attempts)
        except EAOSError as exc:
            if mode == "llm":
                raise
            reason = f"{exc.code.value}: {exc.message}"
            logger.warning("LLM planning failed; using rule planner", extra={"reason": reason[:300]})
    else:
        reason = None
    spec = rule_planner.plan_spec(objective, dataset_csv, list((artifacts or {}).keys()))
    return PlanningOutcome(spec, mode, "rule", fallback_reason=reason, warnings=check_plan(spec, view),
                           attempts=attempts)

