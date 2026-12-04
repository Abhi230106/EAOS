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
import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from app.compiler.plan_compiler import ARTIFACT_KEY, CapabilityView, check_plan, expected_producer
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
    """One line per distinct agent. Instances of the same agent (D-32: same capabilities, description and
    schemas) are listed once: which instance runs a task is decided at run time by selection, and listing every
    instance doubled the prompt and lowered the local model's plan accuracy (evaluation run 20261125T102400Z)."""
    groups: dict[tuple, list] = {}
    for a in view.runnable_agents:
        sig = (a.capabilities, a.description, json.dumps(a.input_schema, sort_keys=True, default=str),
               json.dumps(a.output_schema, sort_keys=True, default=str))
        groups.setdefault(sig, []).append(a)
    lines = []
    for members in groups.values():
        a = min(members, key=lambda m: m.agent_key)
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


def _file_inputs(view: CapabilityView) -> str:
    """Input names that are file names for every agent accepting them (D-31). Listed once in the rules: marking
    them per agent made the model add tasks that only "load" files (measured in docs/evaluation.md)."""
    agents = view.runnable_agents
    marked = {n for a in agents for n in a.artifact_inputs}
    names = sorted(n for n in marked if all(n in a.artifact_inputs for a in agents if n in (a.input_fields or ())))
    return ", ".join(f"'{n}'" for n in names) or "none"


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
        f"do not pass it as an input. File-name inputs ({_file_inputs(view)}) take artifact file names from "
        "'Artifacts', only through input_values (e.g. {\"source\": \"app.log\"}); never wire another task's output into "
        "them. Every agent reads its own files, so never add a task that only loads or profiles a file for "
        "another agent.\n"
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


def _grounded(value: Any, objective: str, artifact_names: set[str]) -> bool:
    """A literal input the model may set: an artifact name, or a value the user wrote in the objective."""
    if isinstance(value, bool):
        return False
    if isinstance(value, str):
        if re.fullmatch(r"-?\d+(\.\d+)?", value.strip()):
            return _grounded(float(value), objective, artifact_names)
        return value in artifact_names or (len(value) >= 2 and value.lower() in objective.lower())
    if isinstance(value, (int, float)):
        return re.search(rf"(?<![\d.]){re.escape(f'{value:g}')}(?![\d])", objective) is not None
    if isinstance(value, list) and value:
        return all(isinstance(v, (str, int, float)) and _grounded(v, objective, artifact_names) for v in value)
    return False


def draft_to_spec(objective: str, draft: PlanDraft, model: str,
                  artifact_names: set[str] | None = None) -> tuple[PlanSpec, list[str]]:
    """Convert the model's draft, applying two deterministic corrections (D-30), each reported in the notes:

    * a reference to a whole task (``"tests"`` as a ref, or a task key given as a literal value) means that
      task's ``findings``, the field every workflow passes downstream; the compiler checks the field exists;
    * an ``input_ref`` to another task implies a dependency on it, so a missing ``depends_on`` entry is added
      (the model often forgets it; the compiler still rejects any cycle this creates);
    * literal inputs that are neither artifact names nor values stated in the objective are dropped, so the
      agent uses its documented defaults: the model must not invent policy (it once narrowed an access
      review's privileged roles to two, which would have hidden findings)."""
    names, keys = artifact_names or set(), {t.key for t in draft.tasks}
    notes: list[str] = []
    tasks = []
    for t in draft.tasks:
        deps = list(t.depends_on)
        refs = dict(t.input_refs)
        for name, ref in list(refs.items()):
            if "." not in ref and ref in keys:
                refs[name] = f"{ref}.findings"
                notes.append(f"task '{t.key}': input '{name}' refers to task '{ref}'; using '{ref}.findings'")
        values = {}
        for name, value in t.input_values.items():
            if isinstance(value, str) and value in keys and value != t.key and value not in names:
                refs[name] = f"{value}.findings"
                notes.append(f"task '{t.key}': input '{name}' named task '{value}'; using '{value}.findings'")
            else:
                values[name] = value
        for name, ref in refs.items():
            upstream = ref.split(".", 1)[0]
            if upstream in keys and upstream != t.key and upstream not in deps:
                deps.append(upstream)
                notes.append(f"task '{t.key}': added dependency on '{upstream}' (input '{name}' refers to it)")
        literals = {}
        for name, value in values.items():
            if _grounded(value, objective, names):
                literals[name] = value
            else:
                notes.append(f"task '{t.key}': dropped input '{name}'={json.dumps(value, default=str)[:60]} "
                             "(not an artifact name or a value from the objective; the agent default applies)")
        tasks.append(TaskSpec(key=t.key, title=t.title, description=t.description,
                              required_capabilities=t.required_capabilities, depends_on=deps,
                              inputs={**literals, **{name: InputRef(ref=ref) for name, ref in refs.items()}},
                              optional=t.optional))
    return PlanSpec(objective=objective, tasks=tasks, planner="llm", model=model, rationale=draft.rationale), notes


def wire_declared_inputs(spec: PlanSpec, view: CapabilityView) -> list[str]:
    """Fill an input the model left empty when the agent declares which step's findings it takes (D-34) and
    exactly one task in the plan does that: wire ``<task>.findings`` and add the dependency. The model often
    plans the right steps but forgets to pass the results on (e.g. log and SLO findings into change
    correlation), which made the step fail at run time."""
    notes: list[str] = []
    for task in spec.tasks:
        consumers = view.runnable_for(task.required_capabilities)
        if not consumers:
            continue
        props = (consumers[0].input_schema or {}).get("properties") or {}
        for name in props:
            want = expected_producer(consumers, name)
            if not want or task.inputs.get(name) is not None:
                continue
            producers = [t for t in spec.tasks if t is not task
                         and any(want in a.capabilities for a in view.runnable_for(t.required_capabilities))]
            if len(producers) != 1:
                continue
            p = producers[0]
            task.inputs[name] = InputRef(ref=f"{p.key}.findings")
            if p.key not in task.depends_on:
                task.depends_on.append(p.key)
            notes.append(f"task '{task.key}': input '{name}' was empty; wired to '{p.key}.findings' "
                         f"(the only step doing {want})")
    return notes


def coerce_literals(spec: PlanSpec, view: CapabilityView, artifact_names: set[str] | None = None) -> list[str]:
    """Fix unambiguous slips in place, against the agents' declared input schemas (D-30): one string where a
    list of strings is expected becomes a one-element list; a numeric string where a number is expected becomes
    that number; a file name put in an input that does not take a file (e.g. ``as_of='iam_users.csv'``) is
    dropped so the agent's default applies (D-36). Anything else is left for the compiler to report."""
    notes = []
    for task in spec.tasks:
        agents = view.runnable_for(task.required_capabilities)
        for name, value in list(task.inputs.items()):
            if hasattr(value, "ref") or not isinstance(value, str):
                continue
            props = [((a.input_schema or {}).get("properties") or {}).get(name) or {} for a in agents]
            if (artifact_names and value in artifact_names and props
                    and all(isinstance(p, dict) and p.get("type") == "string" and not p.get(ARTIFACT_KEY)
                            for p in props)):
                del task.inputs[name]
                notes.append(f"task '{task.key}': dropped input '{name}'={value!r} (a file name, but '{name}' "
                             "does not take a file; the agent default applies)")
                continue
            types = {p.get("type") for p in props if isinstance(p, dict)}
            new: Any = value
            if types == {"array"}:
                new = [value]
            elif types and types <= {"number", "integer"} and re.fullmatch(r"-?\d+(\.\d+)?", value.strip()):
                num = float(value)
                new = int(num) if num.is_integer() else num
            if new is not value:
                task.inputs[name] = new
                notes.append(f"task '{task.key}': input '{name}' {value!r} -> {json.dumps(new)}")
    return notes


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
                spec, notes = draft_to_spec(objective, result.parsed, result.model, set(artifacts or {}))
                record["corrections"] = notes + coerce_literals(spec, view, set(artifacts or {})) + wire_declared_inputs(spec, view)
                issues = check_plan(spec, view, set(artifacts) if artifacts is not None else None)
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
    names = set(artifacts) if artifacts is not None else None
    return PlanningOutcome(spec, mode, "rule", fallback_reason=reason, warnings=check_plan(spec, view, names),
                           attempts=attempts)

