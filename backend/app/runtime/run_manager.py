"""v1 runtime: executes a validated plan as a persisted run (Stage 4).

Responsibilities
* Validate the plan graph, persist the run, and drive it in a background task.
* Lifecycle per task: PENDING -> READY -> RUNNING -> (RETRYING -> RUNNING)* ->
  SUCCEEDED | FAILED | TIMED_OUT | CANCELLED; dependents of a task that did not
  succeed become BLOCKED. Every transition goes through
  ``RunRepository.transition_task``, which enforces the lifecycle table.
* Bounded concurrency: a per-run ``max_parallel`` limit plus each agent's
  ``max_concurrency`` (process-wide).
* Retries with exponential backoff and jitter for retryable errors only;
  per-attempt timeouts; cooperative cancellation.
* Every attempt, routing decision, output and event is persisted.

Cancellation is cooperative: a run's cancel event is raced against waiting,
agent execution and backoff sleeps. Only the agent's own coroutine is ever
cancelled, never a coroutine in the middle of a database write.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import random
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import jsonschema
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.base import BaseAgent
from app.compiler.plan_compiler import CompiledPlan, compile_plan
from app.contracts.agent import AgentError, AgentResult, RetryPolicy
from app.contracts.enums import RunState, TaskState
from app.contracts.plan import PlanSpec
from app.contracts.selection import SelectionWeights
from app.core.backoff import backoff_delay  # noqa: F401 (re-exported)
from app.core.errors import EAOSError, ErrorCode
from app.core.logging import get_logger
from app.db.models import DatasetRow, RunRow, TaskAttemptRow
from app.db.repositories import RunRepository
from app.db.session import get_sessionmaker
from app.registry.catalog import AgentCatalog, agent_catalog
from app.runtime.context import ScopedTools, TaskContext, resolve_path
from app.runtime.faults import FaultInjector, InjectedFault, fault_injector
from app.selection.selector import select_agent
from app.telemetry import otel
from app.tools.fabric import tool_fabric

logger = get_logger(__name__)

TERMINAL_RUN_STATES = {RunState.SUCCEEDED, RunState.PARTIALLY_SUCCEEDED, RunState.FAILED, RunState.CANCELLED}
MAX_DATASET_BYTES = 5 * 1024 * 1024
INTERRUPTED_MESSAGE = "the API process stopped while this run was in progress; it was not resumed"


MAX_ARTIFACTS = 10
MAX_ARTIFACTS_TOTAL_BYTES = 20 * 1024 * 1024
_ARTIFACT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
_CONTENT_TYPES = {".csv": "text/csv", ".json": "application/json", ".xml": "application/xml", ".log": "text/plain",
                  ".txt": "text/plain", ".md": "text/markdown", ".py": "text/x-python", ".yaml": "application/yaml",
                  ".yml": "application/yaml", ".toml": "application/toml", ".diff": "text/x-diff"}


def _content_type(name: str) -> str:
    return _CONTENT_TYPES.get(Path(name).suffix.lower(), "text/plain")


def validate_artifacts(artifacts: dict[str, str]) -> dict[str, str]:
    """Names are file-like identifiers; each artifact is non-empty text within the size limits."""
    if len(artifacts) > MAX_ARTIFACTS:
        raise EAOSError(ErrorCode.INVALID_INPUT, f"at most {MAX_ARTIFACTS} artifacts per run")
    total = 0
    for name, text in artifacts.items():
        if not _ARTIFACT_NAME.match(name):
            raise EAOSError(ErrorCode.INVALID_INPUT, f"invalid artifact name '{name}' (letters, digits, . _ -)")
        size = len(text.encode("utf-8"))
        if not text.strip():
            raise EAOSError(ErrorCode.INVALID_INPUT, f"artifact '{name}' is empty")
        if size > MAX_DATASET_BYTES:
            raise EAOSError(ErrorCode.INVALID_INPUT, f"artifact '{name}' exceeds {MAX_DATASET_BYTES} bytes")
        total += size
    if total > MAX_ARTIFACTS_TOTAL_BYTES:
        raise EAOSError(ErrorCode.INVALID_INPUT, f"artifacts exceed {MAX_ARTIFACTS_TOTAL_BYTES} bytes in total")
    return artifacts


def _err(code: ErrorCode, message: str, retryable: bool | None = None, **extra: Any) -> dict[str, Any]:
    e = AgentError(code=code, message=message, retryable=retryable)
    return {"code": e.code.value, "message": e.message, "retryable": e.retryable, **extra}


@dataclass
class _Outcome:
    kind: str  # ok | error | timeout | cancelled
    duration_ms: float
    result: AgentResult | None = None
    error: dict[str, Any] | None = None


@dataclass
class _RunHandle:
    cancel: asyncio.Event = field(default_factory=asyncio.Event)
    reason: str = "cancelled by request"
    task: asyncio.Task | None = None


async def _wait_or_cancel(aw: Awaitable[Any], cancel: asyncio.Event) -> asyncio.Future | None:
    """Await ``aw`` unless ``cancel`` fires first. Returns the finished future, or None if cancelled."""
    work = asyncio.ensure_future(aw)
    if cancel.is_set():
        work.cancel()
        with suppress(BaseException):
            await work
        return None
    stop = asyncio.create_task(cancel.wait())
    done, _ = await asyncio.wait({work, stop}, return_when=asyncio.FIRST_COMPLETED)
    if work in done:
        stop.cancel()
        return work
    work.cancel()
    with suppress(BaseException):
        await work
    return None


class RunManager:
    def __init__(
        self,
        catalog: AgentCatalog,
        *,
        sessionmaker: Callable[[], async_sessionmaker[AsyncSession]] = get_sessionmaker,
        tools: Any = tool_fabric,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        rng: random.Random | None = None,
        default_max_parallel: int = 4,
        llm: Callable[[], Any] | None = None,
        faults: FaultInjector | None = None,
        selection_rng: random.Random | None = None,
    ):
        self._catalog = catalog
        self._llm = llm  # returns the model gateway; None -> app.llm.gateway.get_llm_gateway
        self._sessionmaker = sessionmaker
        self._tools = tools
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._faults = faults if faults is not None else fault_injector
        self._selection_rng = selection_rng or random.Random()
        self.default_max_parallel = default_max_parallel
        self._handles: dict[uuid.UUID, _RunHandle] = {}
        self._agent_slots: dict[str, asyncio.Semaphore] = {}
        self._in_flight: dict[str, int] = {}

    def _session(self) -> AsyncSession:
        return self._sessionmaker()()

    def is_active(self, run_id: uuid.UUID) -> bool:
        return run_id in self._handles

    def _gateway(self) -> Any:
        if self._llm is not None:
            return self._llm()
        from app.llm.gateway import get_llm_gateway
        return get_llm_gateway()

    def in_flight(self, agent_key: str) -> int:
        """Attempts this process is executing on ``agent_key`` right now (selection load feature)."""
        return self._in_flight.get(agent_key, 0)

    # ================================================================ public
    async def submit(self, plan: PlanSpec, *, dataset_csv: str | None = None,
                     artifacts: dict[str, str] | None = None,
                     max_parallel: int | None = None, weights: SelectionWeights | None = None,
                     selection_strategy: str | None = None,
                     planning: dict[str, Any] | None = None, created_by: str | None = None) -> RunRow:
        """Validate, persist and start a run. Returns the PENDING run row; execution continues in background.

        ``dataset_csv`` is the run's primary dataset; ``artifacts`` are further named text inputs
        (logs, specs, reports, code, ...) that agents read with ``ctx.artifact(name)``.
        """
        compiled = compile_plan(plan)
        max_parallel = max_parallel or self.default_max_parallel
        artifacts = validate_artifacts(artifacts or {})
        async with self._session() as s:
            repo = RunRepository(s)
            dataset_id = await self._store_dataset(s, dataset_csv) if dataset_csv is not None else None
            options: dict[str, Any] = {"max_parallel": max_parallel}
            if created_by:
                options["created_by"] = created_by
            if artifacts:
                options["artifacts"] = {name: str(await self._store_artifact(s, name, text))
                                        for name, text in artifacts.items()}
            if weights is not None:
                options["weights"] = weights.model_dump()
            if selection_strategy is not None:
                options["selection_strategy"] = selection_strategy
            if planning is not None:
                options["planning"] = planning
            run = await repo.create_run(plan, dataset_id=dataset_id, options=options)
            await repo.append_event(run.id, "RUN_CREATED", f"run created with {len(plan.tasks)} task(s)",
                                    payload={"planner": plan.planner, "planning": planning, "created_by": created_by,
                                             "order": list(compiled.order),
                                             "max_parallel": max_parallel})
            await s.commit()
        handle = _RunHandle()
        self._handles[run.id] = handle
        handle.task = asyncio.create_task(self._drive(run.id, compiled, max_parallel, handle), name=f"run-{run.id}")
        handle.task.add_done_callback(lambda _t, rid=run.id: self._handles.pop(rid, None))
        return run

    async def wait(self, run_id: uuid.UUID, timeout: float | None = None) -> None:
        """Wait for an active run to finish (tests, shutdown)."""
        handle = self._handles.get(run_id)
        if handle and handle.task:
            await asyncio.wait_for(asyncio.shield(handle.task), timeout)

    async def cancel(self, run_id: uuid.UUID, *, reason: str = "cancelled by request") -> None:
        async with self._session() as s:
            run = await RunRepository(s).require_run(run_id)
            if run.state in TERMINAL_RUN_STATES:
                raise EAOSError(ErrorCode.CONFLICT, f"run {run_id} is already {run.state.value}")
        handle = self._handles.get(run_id)
        if handle is not None:
            handle.reason = reason
            handle.cancel.set()
            await self.wait(run_id, timeout=30)
        else:  # not executing in this process (e.g. left over from a crash): settle it in the DB
            await self._settle_orphan(run_id, RunState.CANCELLED, reason)

    async def shutdown(self, timeout: float = 15) -> None:
        handles = list(self._handles.values())
        for h in handles:
            h.reason = "the API process is shutting down"
            h.cancel.set()
        tasks = [h.task for h in handles if h.task]
        if tasks:
            await asyncio.wait(tasks, timeout=timeout)

    async def recover_interrupted(self) -> list[uuid.UUID]:
        """Mark runs left non-terminal by a previous process as FAILED (they are not resumed)."""
        async with self._session() as s:
            ids = [r.id for r in await RunRepository(s).interrupted_runs() if r.id not in self._handles]
        for run_id in ids:
            await self._settle_orphan(run_id, RunState.FAILED, INTERRUPTED_MESSAGE)
        if ids:
            logger.warning("interrupted runs marked FAILED", extra={"count": len(ids)})
        return ids

    # ============================================================ run driver
    async def _drive(self, run_id: uuid.UUID, compiled: CompiledPlan, max_parallel: int,
                     handle: _RunHandle) -> None:
        attrs = {"eaos.run_id": str(run_id), "eaos.planner": compiled.plan.planner,
                 "eaos.task_count": len(compiled.plan.tasks), "eaos.max_parallel": max_parallel}
        with otel.tracer().start_as_current_span("eaos.run", attributes=attrs) as span:
            try:
                await self._drive_inner(run_id, compiled, max_parallel, handle, span)
            except Exception as exc:  # noqa: BLE001 — never leave a run silently RUNNING
                logger.exception("run driver crashed", extra={"run_id": str(run_id)})
                span.record_exception(exc)
                otel.mark(span, False, "run driver crashed")
                with suppress(Exception):
                    await self._settle_orphan(run_id, RunState.FAILED, f"internal error: {type(exc).__name__}: {exc}")

    async def _drive_inner(self, run_id: uuid.UUID, compiled: CompiledPlan, max_parallel: int,
                           handle: _RunHandle, span: Any) -> None:
        specs = {t.key: t for t in compiled.plan.tasks}
        states: dict[str, TaskState] = {k: TaskState.PENDING for k in specs}
        slots = asyncio.Semaphore(max_parallel)

        async with self._session() as s:
            repo = RunRepository(s)
            await repo.set_run_state(run_id, RunState.RUNNING)
            await repo.append_event(run_id, "RUN_STARTED", "run started",
                                    payload={"trace_id": otel.trace_id_hex(span)})
            await s.commit()

        running: dict[asyncio.Task, str] = {}
        while not handle.cancel.is_set():
            launched = set(running.values())
            for key in compiled.order:
                if (states[key] == TaskState.PENDING and key not in launched
                        and all(self._dependency_met(specs[d], states[d]) for d in specs[key].depends_on)):
                    t = asyncio.create_task(self._run_task(run_id, key, slots, handle.cancel), name=f"{run_id}:{key}")
                    running[t] = key
            if not running:
                break
            stop = asyncio.create_task(handle.cancel.wait())
            done, _ = await asyncio.wait([*running, stop], return_when=asyncio.FIRST_COMPLETED)
            stop.cancel()
            for t in done:
                if t is stop:
                    continue
                key = running.pop(t)
                states[key] = t.result()
                if states[key] != TaskState.SUCCEEDED and not specs[key].optional:
                    await self._block_downstream(run_id, compiled, key, states)

        if running:  # cancelled: tasks observe the event and settle themselves
            for t, key in running.items():
                states[key] = await t
                if states[key] not in (TaskState.SUCCEEDED, TaskState.CANCELLED) and not specs[key].optional:
                    await self._block_downstream(run_id, compiled, key, states)

        async with self._session() as s:
            repo = RunRepository(s)
            if handle.cancel.is_set():
                for key, state in states.items():
                    if state == TaskState.PENDING:
                        task = await repo.get_task(run_id, key)
                        await repo.transition_task(task, TaskState.CANCELLED,
                                                   error=_err(ErrorCode.CANCELLED, handle.reason, False))
                        states[key] = TaskState.CANCELLED
                final, error = RunState.CANCELLED, {"code": ErrorCode.CANCELLED.value, "message": handle.reason}
            else:
                final, error = self._outcome(specs, states)
            await repo.set_run_state(run_id, final, error=error)
            counts: dict[str, int] = {}
            for st in states.values():
                counts[st.value] = counts.get(st.value, 0) + 1
            await repo.append_event(run_id, "RUN_FINISHED", f"run finished: {final.value}",
                                    payload={"state": final.value, "task_states": counts})
            await s.commit()
        span.set_attribute("eaos.run_state", final.value)
        for st, n in counts.items():
            span.set_attribute(f"eaos.tasks.{st.lower()}", n)
        otel.mark(span, final in (RunState.SUCCEEDED, RunState.PARTIALLY_SUCCEEDED), final.value)
        logger.info("run finished", extra={"run_id": str(run_id), "state": final.value})

    @staticmethod
    def _dependency_met(spec: Any, state: TaskState) -> bool:
        """A dependency is met when it succeeded, or when it is optional and finished any other way
        (its dependents then run without its outputs; see ``unavailable_inputs``)."""
        return state == TaskState.SUCCEEDED or (spec.optional and state.is_terminal)

    @staticmethod
    def _outcome(specs: dict, states: dict[str, TaskState]) -> tuple[RunState, dict | None]:
        unsuccessful = {k: s.value for k, s in states.items() if s != TaskState.SUCCEEDED}
        if not unsuccessful:
            return RunState.SUCCEEDED, None
        error = {"code": "TASKS_UNSUCCESSFUL",
                 "message": f"{len(unsuccessful)} task(s) did not succeed", "tasks": unsuccessful}
        if all(specs[k].optional for k in unsuccessful):
            return RunState.PARTIALLY_SUCCEEDED, error
        return RunState.FAILED, error

    async def _block_downstream(self, run_id: uuid.UUID, compiled: CompiledPlan, key: str,
                                states: dict[str, TaskState]) -> None:
        cause = states[key]
        async with self._session() as s:
            repo = RunRepository(s)
            for d in compiled.downstream(key):
                if states[d] != TaskState.PENDING:
                    continue
                task = await repo.get_task(run_id, d)
                await repo.transition_task(task, TaskState.BLOCKED, error=_err(
                    ErrorCode.DEPENDENCY_FAILED, f"upstream task '{key}' ended {cause.value}", False, upstream=key))
                await repo.append_event(run_id, "TASK_BLOCKED", f"'{d}' blocked: upstream '{key}' ended {cause.value}",
                                        run_task_id=task.id, payload={"upstream": key, "upstream_state": cause.value})
                states[d] = TaskState.BLOCKED
            await s.commit()

    # =========================================================== task driver
    async def _run_task(self, run_id: uuid.UUID, key: str, slots: asyncio.Semaphore,
                        cancel: asyncio.Event) -> TaskState:
        with otel.tracer().start_as_current_span("eaos.task", attributes={"eaos.task_key": key}) as span:
            try:
                state = await self._run_task_inner(run_id, key, slots, cancel)
            except Exception as exc:  # noqa: BLE001
                logger.exception("task driver crashed", extra={"run_id": str(run_id), "task": key})
                span.record_exception(exc)
                state = await self._force_fail(run_id, key, f"internal error: {type(exc).__name__}: {exc}")
            span.set_attribute("eaos.task_state", state.value)
            otel.mark(span, state == TaskState.SUCCEEDED, state.value)
            return state

    async def _run_task_inner(self, run_id: uuid.UUID, key: str, slots: asyncio.Semaphore,
                              cancel: asyncio.Event) -> TaskState:
        async with self._session() as s:
            repo = RunRepository(s)
            task = await repo.get_task(run_id, key)
            await repo.transition_task(task, TaskState.READY)
            await repo.append_event(run_id, "TASK_READY", f"'{key}' dependencies satisfied", run_task_id=task.id)
            await s.commit()

        acquired = await _wait_or_cancel(slots.acquire(), cancel)
        if acquired is None:
            return await self._finish_cancelled(run_id, key, None)
        try:
            return await self._execute_task(run_id, key, cancel)
        finally:
            slots.release()

    async def _execute_task(self, run_id: uuid.UUID, key: str, cancel: asyncio.Event) -> TaskState:
        # ---- resolve inputs and select an agent (one transaction) ----
        async with self._session() as s:
            repo = RunRepository(s)
            task = await repo.get_task(run_id, key)
            run = await repo.require_run(run_id)
            try:
                inputs, unavailable = await self._resolve_inputs(repo, run_id, task.inputs)
            except KeyError as missing:
                return await self._fail_now(s, task, TaskState.FAILED, _err(
                    ErrorCode.INVALID_INPUT, f"upstream output has no field '{missing.args[0]}'", False))

            weights = SelectionWeights(**run.options["weights"]) if run.options.get("weights") else None
            strategy = run.options.get("selection_strategy")
            with otel.tracer().start_as_current_span("eaos.select") as sel_span:
                sel = await select_agent(s, self._catalog, list(task.required_capabilities),
                                         weights=weights, in_flight=self.in_flight, strategy=strategy,
                                         rng=self._selection_rng)
                sel_span.set_attributes({"eaos.capabilities": list(task.required_capabilities),
                                         "eaos.eligible": len(sel.ranked), "eaos.rejected": len(sel.rejected),
                                         "eaos.agent": sel.chosen_key or "",
                                         "eaos.score": sel.ranked[0]["score"] if sel.ranked else 0.0})
                otel.mark(sel_span, sel.agent is not None, "no eligible agent")
            await repo.record_selection(task, attempt_no=task.attempt_count + 1,
                                        chosen_agent_id=sel.row.id if sel.row else None,
                                        weights=sel.weights, ranked=sel.ranked, rejected=sel.rejected)
            if sel.agent is None or sel.row is None:
                return await self._fail_now(s, task, TaskState.FAILED, _err(
                    ErrorCode.NO_ELIGIBLE_AGENT,
                    f"no eligible agent for capabilities {sorted(task.required_capabilities)}", False,
                    rejected=sel.rejected))
            agent, agent_row_id = sel.agent, sel.row.id
            top = sel.ranked[0]
            await repo.append_event(run_id, "AGENT_SELECTED",
                                    f"'{key}' -> {sel.row.agent_key} (score {top['score']:.3f}, "
                                    f"{len(sel.ranked)} eligible, {len(sel.rejected)} rejected)",
                                    run_task_id=task.id, agent_id=agent_row_id,
                                    payload={"score": top["score"], "features": top["features"],
                                             "eligible": [c["agent_key"] for c in sel.ranked],
                                             "rejected": sel.rejected})
            dataset_csv = await self._load_dataset(s, run.dataset_id)
            run_artifacts = await self._load_artifacts(s, run.options.get("artifacts") or {})
            title, description, task_id, objective = task.title, task.description, task.id, run.objective
            capabilities = list(task.required_capabilities)
            retry_policy, task_timeout = task.retry_policy, task.timeout_s

            contract = agent.contract
            try:
                jsonschema.validate(inputs, contract.input_schema)
            except jsonschema.ValidationError as exc:
                return await self._fail_now(s, task, TaskState.FAILED, _err(
                    ErrorCode.INVALID_INPUT, f"inputs do not match {contract.agent_id} input_schema: {exc.message}",
                    False))
            await s.commit()

        policy = RetryPolicy(**retry_policy) if retry_policy else contract.retry_policy
        timeout = task_timeout or contract.timeout_s

        # ---- attempts ----
        attempt_no = 0
        failed_on: set[str] = set()
        while True:
            attempt_no += 1
            async with self._session() as s:
                repo = RunRepository(s)
                task = await repo.get_task(run_id, key)
                await repo.transition_task(task, TaskState.RUNNING, assigned_agent_id=agent_row_id)
                attempt = await repo.start_attempt(task, agent_id=agent_row_id, agent_key=contract.agent_id)
                await repo.append_event(run_id, "TASK_STARTED", f"'{key}' attempt {attempt.attempt_no} on "
                                        f"{contract.agent_id}", run_task_id=task_id, agent_id=agent_row_id,
                                        payload={"attempt": attempt.attempt_no, "timeout_s": timeout})
                await s.commit()
                attempt_id = attempt.id

            ctx = TaskContext(run_id=run_id, task_key=key, title=title, description=description,
                              attempt_no=attempt_no, inputs=inputs, dataset_csv=dataset_csv, artifacts=run_artifacts,
                              tools=ScopedTools(self._tools, contract.permitted_tools),
                              task_id=task_id, objective=objective, unavailable_inputs=unavailable,
                              llm=self._gateway())
            with otel.tracer().start_as_current_span("eaos.attempt", attributes={
                    "eaos.agent": contract.agent_id, "eaos.attempt": attempt_no, "eaos.timeout_s": timeout}) as a_span:
                out = await self._attempt(agent, ctx, timeout, cancel)
                a_span.set_attributes({"eaos.outcome": out.kind, "eaos.duration_ms": out.duration_ms})
                if out.error:
                    a_span.set_attribute("eaos.error_code", out.error["code"])
                otel.mark(a_span, out.kind == "ok", out.kind)

            if out.kind == "ok":
                assert out.result is not None
                problem = self._output_problem(out.result.output, contract.output_schema)
                if problem:
                    out = _Outcome("error", out.duration_ms, error=_err(ErrorCode.OUTPUT_VALIDATION_FAILED, problem, False))

            async with self._session() as s:
                repo = RunRepository(s)
                task = await repo.get_task(run_id, key)
                attempt = await s.get(TaskAttemptRow, attempt_id)
                await self._persist_agent_events(repo, run_id, task_id, agent_row_id, ctx)
                metrics = {"duration_ms": out.duration_ms, "tool_calls": ctx.tools.calls}

                if out.kind == "ok":
                    result = out.result
                    assert result is not None and result.output is not None
                    metrics.update({k: v for k, v in result.metrics.model_dump().items() if v is not None})
                    await repo.finish_attempt(attempt, TaskState.SUCCEEDED, duration_ms=out.duration_ms, metrics=metrics)
                    await repo.transition_task(task, TaskState.SUCCEEDED, output=result.output,
                                               findings_kind=result.findings_kind, error=None)
                    await repo.put_context(run_id, key, result.output, written_by_task_id=task_id)
                    await repo.append_event(run_id, "TASK_SUCCEEDED", f"'{key}' succeeded in {out.duration_ms:.0f} ms",
                                            run_task_id=task_id, agent_id=agent_row_id,
                                            payload={"attempt": attempt_no, "findings_kind": result.findings_kind.value})
                    await s.commit()
                    return TaskState.SUCCEEDED

                if out.kind == "cancelled":
                    error = _err(ErrorCode.CANCELLED, "cancelled while running", False)
                    await repo.finish_attempt(attempt, TaskState.CANCELLED, duration_ms=out.duration_ms,
                                              error=error, metrics=metrics)
                    await s.commit()
                    return await self._finish_cancelled(run_id, key, task_id)

                timed_out = out.kind == "timeout"
                error = out.error or _err(ErrorCode.TIMEOUT, f"attempt exceeded {timeout} s")
                attempt_state = TaskState.TIMED_OUT if timed_out else TaskState.FAILED
                await repo.finish_attempt(attempt, attempt_state, duration_ms=out.duration_ms, error=error,
                                          metrics=metrics)
                if error["retryable"] and attempt_no < policy.max_attempts and not cancel.is_set():
                    delay = backoff_delay(policy, attempt_no, self._rng)
                    failed_on.add(contract.agent_id)
                    switched = await self._failover(s, repo, run_id, task, capabilities, failed_on, attempt_no + 1,
                                                    weights, strategy, inputs)
                    if switched is not None:
                        agent, agent_row_id, contract = switched
                        delay = 0.0  # another instance: no reason to back off
                    await repo.transition_task(task, TaskState.RETRYING, error=error)
                    await repo.append_event(run_id, "TASK_RETRYING",
                                            f"'{key}' attempt {attempt_no} {attempt_state.value.lower()}: "
                                            f"{error['message']}; retrying in {delay:.2f} s",
                                            run_task_id=task_id, agent_id=agent_row_id,
                                            payload={"attempt": attempt_no, "delay_s": round(delay, 3), "error": error})
                    await s.commit()
                else:
                    final = TaskState.TIMED_OUT if timed_out else TaskState.FAILED
                    await repo.transition_task(task, final, error=error)
                    await repo.append_event(run_id, f"TASK_{final.value}",
                                            f"'{key}' {final.value.lower()} after {attempt_no} attempt(s): "
                                            f"{error['message']}", run_task_id=task_id, agent_id=agent_row_id,
                                            payload={"attempts": attempt_no, "error": error})
                    await s.commit()
                    return final

            if await _wait_or_cancel(self._sleep(delay), cancel) is None:
                return await self._finish_cancelled(run_id, key, task_id)

    async def _failover(self, s: AsyncSession, repo: RunRepository, run_id: uuid.UUID, task: Any,
                        capabilities: list[str], failed_on: set[str], next_attempt: int,
                        weights: SelectionWeights | None, strategy: str | None,
                        inputs: dict[str, Any]) -> tuple[BaseAgent, uuid.UUID, Any] | None:
        """Before a retry, pick another eligible instance that has not failed this task (D-32), or None to
        retry on the same one. The decision is recorded like the first selection."""
        sel = await select_agent(s, self._catalog, capabilities, weights=weights, in_flight=self.in_flight,
                                 strategy=strategy, rng=self._selection_rng, exclude=failed_on)
        if sel.agent is None or sel.row is None:
            return None
        try:
            jsonschema.validate(inputs, sel.agent.contract.input_schema)
        except jsonschema.ValidationError:
            return None
        await repo.record_selection(task, attempt_no=next_attempt, chosen_agent_id=sel.row.id, weights=sel.weights,
                                    ranked=sel.ranked, rejected=sel.rejected)
        top = sel.ranked[0]
        await repo.append_event(run_id, "AGENT_SELECTED",
                                f"'{task.task_key}' fails over to {sel.row.agent_key} for attempt {next_attempt} "
                                f"(score {top['score']:.3f}; excluded after failing: {sorted(failed_on)})",
                                run_task_id=task.id, agent_id=sel.row.id,
                                payload={"score": top["score"], "features": top["features"], "failover": True,
                                         "excluded": sorted(failed_on),
                                         "eligible": [c["agent_key"] for c in sel.ranked]})
        return sel.agent, sel.row.id, sel.agent.contract

    async def _attempt(self, agent: BaseAgent, ctx: TaskContext, timeout: float,
                       cancel: asyncio.Event) -> _Outcome:
        contract = agent.contract
        slot = self._agent_slots.setdefault(contract.agent_id, asyncio.Semaphore(contract.max_concurrency))
        if await _wait_or_cancel(slot.acquire(), cancel) is None:
            return _Outcome("cancelled", 0.0)
        started = time.perf_counter()
        self._in_flight[contract.agent_id] = self._in_flight.get(contract.agent_id, 0) + 1
        delay, inject, spec = self._faults.draw(contract.agent_id)

        async def run_once():
            if delay:
                await asyncio.sleep(delay)  # injected latency counts in the measured duration
            if inject:
                assert spec is not None
                raise InjectedFault(contract.agent_id, spec.failure_rate)
            return await agent.run(ctx)

        try:
            fut = await _wait_or_cancel(asyncio.wait_for(run_once(), timeout), cancel)
        finally:
            self._in_flight[contract.agent_id] -= 1
            slot.release()
        duration = round((time.perf_counter() - started) * 1000, 3)
        if fut is None:
            return _Outcome("cancelled", duration)
        try:
            result = fut.result()
        except TimeoutError:
            return _Outcome("timeout", duration, error=_err(ErrorCode.TIMEOUT, f"attempt exceeded {timeout} s"))
        except InjectedFault as exc:
            return _Outcome("error", duration, error=_err(exc.code, exc.message, exc.retryable, injected=True))
        except EAOSError as exc:
            return _Outcome("error", duration, error=_err(exc.code, exc.message, exc.retryable))
        except NotImplementedError as exc:
            return _Outcome("error", duration, error=_err(ErrorCode.AGENT_ERROR, str(exc), False))
        except Exception as exc:  # noqa: BLE001 — an agent crash is a classified, retryable failure
            return _Outcome("error", duration, error=_err(ErrorCode.AGENT_ERROR, f"{type(exc).__name__}: {exc}"))
        if not isinstance(result, AgentResult):
            return _Outcome("error", duration, error=_err(
                ErrorCode.OUTPUT_VALIDATION_FAILED, f"agent returned {type(result).__name__}, not AgentResult", False))
        if not result.succeeded:
            assert result.error is not None
            e = result.error
            return _Outcome("error", duration, error={"code": e.code.value, "message": e.message,
                                                      "retryable": bool(e.retryable)})
        return _Outcome("ok", duration, result=result)

    @staticmethod
    def _output_problem(output: Any, schema: dict[str, Any]) -> str | None:
        try:
            json.dumps(output, allow_nan=False)
        except (TypeError, ValueError) as exc:
            return f"output is not JSON-serialisable: {exc}"
        try:
            jsonschema.validate(output, schema)
        except jsonschema.ValidationError as exc:
            return f"output does not match output_schema: {exc.message}"
        return None

    # ============================================================== helpers
    async def _resolve_inputs(self, repo: RunRepository, run_id: uuid.UUID,
                              stored: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
        """Resolve declared inputs. Refs to an (optional) upstream that did not succeed are left out
        and reported in the second value as ``{input_name: "upstream 'k' ended STATE"}``."""
        resolved: dict[str, Any] = {}
        unavailable: dict[str, str] = {}
        for name, spec in stored.items():
            if "ref" in spec:
                upstream, path = spec["ref"].split(".", 1)
                task = await repo.get_task(run_id, upstream)
                if task.state != TaskState.SUCCEEDED:
                    unavailable[name] = f"upstream '{upstream}' ended {task.state.value}"
                    continue
                resolved[name] = resolve_path(task.output, path)
            else:
                resolved[name] = spec.get("value")
        return resolved, unavailable

    async def _fail_now(self, s: AsyncSession, task: Any, state: TaskState, error: dict) -> TaskState:
        repo = RunRepository(s)
        await repo.transition_task(task, state, error=error)
        await repo.append_event(task.run_id, f"TASK_{state.value}", f"'{task.task_key}' {state.value.lower()}: "
                                f"{error['message']}", run_task_id=task.id, payload={"error": error})
        await s.commit()
        return state

    async def _finish_cancelled(self, run_id: uuid.UUID, key: str, task_id: uuid.UUID | None) -> TaskState:
        async with self._session() as s:
            repo = RunRepository(s)
            task = await repo.get_task(run_id, key)
            if not task.state.is_terminal:
                await repo.transition_task(task, TaskState.CANCELLED, error=_err(ErrorCode.CANCELLED, "run cancelled", False))
                await repo.append_event(run_id, "TASK_CANCELLED", f"'{key}' cancelled", run_task_id=task.id)
            await s.commit()
            return task.state

    async def _force_fail(self, run_id: uuid.UUID, key: str, message: str) -> TaskState:
        async with self._session() as s:
            repo = RunRepository(s)
            task = await repo.get_task(run_id, key)
            if task.state.is_terminal:
                return task.state
            target = TaskState.CANCELLED if task.state == TaskState.PENDING else TaskState.FAILED
            await self._close_open_attempts(s, run_id, task.id)
            return await self._fail_now(s, task, target, _err(ErrorCode.INTERNAL, message, False))

    async def _close_open_attempts(self, s: AsyncSession, run_id: uuid.UUID, task_id: uuid.UUID | None = None) -> None:
        stmt = select(TaskAttemptRow).where(TaskAttemptRow.run_id == run_id, TaskAttemptRow.state == TaskState.RUNNING)
        if task_id is not None:
            stmt = stmt.where(TaskAttemptRow.run_task_id == task_id)
        for attempt in (await s.execute(stmt)).scalars().all():
            await RunRepository(s).finish_attempt(attempt, TaskState.FAILED,
                                                  error=_err(ErrorCode.INTERNAL, "attempt never finished", False))

    async def _settle_orphan(self, run_id: uuid.UUID, final: RunState, reason: str) -> None:
        """Settle a run that no driver in this process owns (crash recovery, cancel of an orphan)."""
        code = ErrorCode.CANCELLED if final == RunState.CANCELLED else ErrorCode.INTERNAL
        async with self._session() as s:
            repo = RunRepository(s)
            run = await repo.require_run(run_id)
            if run.state in TERMINAL_RUN_STATES:
                return
            await self._close_open_attempts(s, run_id)
            for task in run.tasks:
                await s.refresh(task)
                if task.state.is_terminal:
                    continue
                target = TaskState.CANCELLED if (final == RunState.CANCELLED or task.state == TaskState.PENDING) \
                    else TaskState.FAILED
                await repo.transition_task(task, target, error=_err(code, reason, False))
            await repo.set_run_state(run_id, final, error={"code": code.value, "message": reason})
            await repo.append_event(run_id, "RUN_FINISHED", f"run {final.value.lower()}: {reason}",
                                    payload={"state": final.value, "reason": reason})
            await s.commit()

    async def _persist_agent_events(self, repo: RunRepository, run_id: uuid.UUID, task_id: uuid.UUID,
                                    agent_id: uuid.UUID, ctx: TaskContext) -> None:
        for ev in ctx.events:
            await repo.append_event(run_id, "AGENT_EVENT", str(ev["message"])[:2000], run_task_id=task_id,
                                    agent_id=agent_id, payload=ev["payload"])

    @staticmethod
    async def _store_dataset(s: AsyncSession, csv_text: str) -> uuid.UUID:
        data = csv_text.encode("utf-8")
        if not data.strip():
            raise EAOSError(ErrorCode.INVALID_INPUT, "dataset_csv is empty")
        if len(data) > MAX_DATASET_BYTES:
            raise EAOSError(ErrorCode.INVALID_INPUT, f"dataset_csv exceeds {MAX_DATASET_BYTES} bytes")
        lines = csv_text.strip().splitlines()
        row = DatasetRow(filename="inline.csv", content_type="text/csv", sha256=hashlib.sha256(data).hexdigest(),
                         size_bytes=len(data), row_count=max(len(lines) - 1, 0),
                         columns=[c.strip() for c in lines[0].split(",")], content=data)
        s.add(row)
        await s.flush()
        return row.id

    @staticmethod
    async def _store_artifact(s: AsyncSession, name: str, text: str) -> uuid.UUID:
        data = text.encode("utf-8")
        row = DatasetRow(filename=name, content_type=_content_type(name), sha256=hashlib.sha256(data).hexdigest(),
                         size_bytes=len(data), row_count=None, columns=None, content=data)
        s.add(row)
        await s.flush()
        return row.id

    @staticmethod
    async def _load_artifacts(s: AsyncSession, ids: dict[str, str]) -> dict[str, str]:
        out: dict[str, str] = {}
        for name, raw_id in ids.items():
            row = await s.get(DatasetRow, uuid.UUID(raw_id))
            if row is not None:
                out[name] = row.content.decode("utf-8")
        return out

    @staticmethod
    async def _load_dataset(s: AsyncSession, dataset_id: uuid.UUID | None) -> str | None:
        if dataset_id is None:
            return None
        row = await s.get(DatasetRow, dataset_id)
        return row.content.decode("utf-8") if row else None


# Process-wide run manager used by the API.
run_manager = RunManager(agent_catalog)
