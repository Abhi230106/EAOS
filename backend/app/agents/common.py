"""Shared helpers for agents: schema shorthand, tool calls, artifact selection, LLM health."""
from __future__ import annotations

import asyncio
import fnmatch
from typing import Any

from app.agents.base import HealthReport
from app.contracts.agent import AgentResult, ExecutionMetrics
from app.contracts.enums import AgentStatus, FindingsKind
from app.core.errors import EAOSError, ErrorCode

OBJ, ARR, STR, NUM, INT = {"type": "object"}, {"type": "array"}, {"type": "string"}, {"type": "number"}, {"type": "integer"}
NULLABLE_STR = {"type": ["string", "null"]}
STR_LIST = {"type": "array", "items": {"type": "string"}}
# Inputs that take the *name* of a run artifact (D-31). The compiler only accepts a supplied artifact name here,
# never another task's output; the planner prompt lists these inputs separately.
ARTIFACT_KEY = "x-eaos-artifact"
ARTIFACT = {"type": "string", ARTIFACT_KEY: True, "description": "name of a run artifact"}
ARTIFACT_LIST = {"type": "array", "items": {"type": "string"}, ARTIFACT_KEY: True,
                 "description": "names of run artifacts"}
# Inputs that take another step's findings declare which capability produces them (D-34): the LLM planner wires a
# missing one to the only step with that capability, and the compiler rejects findings from the wrong kind of step.
FROM_KEY = "x-eaos-from"


def findings_from(capability: str) -> dict[str, Any]:
    return {"type": "object", FROM_KEY: capability, "description": f"findings of the step that does {capability}"}

# Uniform output of the enterprise agents: one line, a compact computed object, and the full result.
STANDARD_OUTPUT = {"type": "object", "required": ["findings", "summary"],
                   "properties": {"findings": OBJ, "summary": STR, "details": OBJ}}


def schema(required: list[str] | None = None, **props: Any) -> dict[str, Any]:
    return {"type": "object", "required": required or [], "properties": props}


async def call_tool(ctx, tool: str, method: str, **kwargs: Any) -> Any:
    """Run a tool off the event loop; unusable input becomes a non-retryable INVALID_INPUT."""
    try:
        return await asyncio.to_thread(ctx.tools.call, tool, method, **kwargs)
    except ValueError as exc:
        raise EAOSError(ErrorCode.INVALID_INPUT, str(exc), retryable=False) from exc


def select_artifacts(ctx, patterns: list[str], input_name: str = "sources") -> dict[str, str]:
    """Artifacts named in input ``sources``, else every run artifact matching one of ``patterns``."""
    names = ctx.inputs.get(input_name)
    if names:
        return {n: ctx.artifact(n) for n in names}
    picked = {n: t for n, t in ctx.artifacts.items() if any(fnmatch.fnmatch(n.lower(), p) for p in patterns)}
    return picked


def pick_source(ctx, default: str, patterns: list[str]) -> tuple[str, str]:
    """An agent's main input: the artifact named by input ``source``; else ``default`` if present; else the single
    artifact matching ``patterns``. With several candidates it asks for an explicit name instead of guessing."""
    if ctx.inputs.get("source") or default in ctx.artifacts:
        return ctx.source(default)
    matches = sorted(n for n in ctx.artifacts if any(fnmatch.fnmatch(n.lower(), p) for p in patterns))
    if len(matches) == 1:
        return matches[0], ctx.artifacts[matches[0]]
    if len(matches) > 1:
        raise EAOSError(ErrorCode.INVALID_INPUT, f"several candidate inputs {matches}; name one with input 'source'",
                        retryable=False)
    return ctx.source(default)


def done(findings: dict[str, Any], summary: str, details: dict[str, Any] | None = None, *,
         kind: FindingsKind = FindingsKind.COMPUTED, metrics: ExecutionMetrics | None = None) -> AgentResult:
    out = {"findings": findings, "summary": summary}
    if details is not None:
        out["details"] = details
    return AgentResult.ok(out, findings_kind=kind, metrics=metrics)


def llm_metrics(result: Any) -> ExecutionMetrics:
    return ExecutionMetrics(tokens_in=result.tokens_in, tokens_out=result.tokens_out, cost_usd=result.cost_usd)


class LLMHealthMixin:
    """Health = the default model provider is reachable and has its model."""

    async def health_check(self, available_tools) -> HealthReport:
        from app.llm.gateway import get_llm_gateway
        try:
            gw = get_llm_gateway()
            status = (await gw.health())["providers"].get(gw.default_provider, {})
        except Exception as exc:  # noqa: BLE001
            return HealthReport(AgentStatus.OFFLINE, {"llm": f"{type(exc).__name__}: {exc}"})
        if not status.get("ok"):
            return HealthReport(AgentStatus.OFFLINE, {"llm": status})
        return HealthReport(AgentStatus.ONLINE, {"llm_provider": gw.default_provider, "model": status.get("default_model")})
