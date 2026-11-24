"""Agent performance derived from execution history (D-13).

Nothing here is stored on the agent row: every number is recomputed from
``task_attempts``, so it is auditable and survives restarts.

* **Reliability** = posterior mean of a Beta(alpha, beta) prior updated with the
  agent's last N *attributable* attempts: (successes + alpha) / (n + alpha + beta).
  With the default Beta(2, 2) prior an agent with no history scores 0.5, and a
  single success moves it to 0.6 — new agents are neither trusted nor punished.
* **Latency** = median duration of the successful attempts in the same window.

Attempts that say nothing about the agent are excluded: cancelled attempts,
attempts that never finished, and failures whose code blames the input or the
platform (INVALID_INPUT, CANCELLED, INTERNAL).
"""
from __future__ import annotations

import statistics
import uuid
from dataclasses import asdict, dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.enums import TaskState
from app.core.config import settings
from app.db.models import TaskAttemptRow

NOT_ATTRIBUTABLE = {"INVALID_INPUT", "CANCELLED", "INTERNAL"}
_COUNTED = (TaskState.SUCCEEDED, TaskState.FAILED, TaskState.TIMED_OUT)


@dataclass(frozen=True)
class AgentMetrics:
    samples: int  # attributable attempts in the window
    successes: int
    failures: int
    timeouts: int
    reliability: float  # Beta posterior mean
    p50_ms: float | None  # median successful duration
    window: int
    prior: tuple[float, float]

    def as_dict(self) -> dict:
        d = asdict(self)
        d["prior"] = {"alpha": self.prior[0], "beta": self.prior[1]}
        return d


def summarise(rows: list[tuple[TaskState, dict | None, float | None]], *, window: int,
              alpha: float, beta: float) -> AgentMetrics:
    """Pure computation over (state, error, duration_ms) rows, newest first."""
    counted = [r for r in rows if r[0] == TaskState.SUCCEEDED
               or (r[1] or {}).get("code") not in NOT_ATTRIBUTABLE][:window]
    successes = sum(1 for s, _, _ in counted if s == TaskState.SUCCEEDED)
    timeouts = sum(1 for s, _, _ in counted if s == TaskState.TIMED_OUT)
    failures = len(counted) - successes - timeouts
    durations = [d for s, _, d in counted if s == TaskState.SUCCEEDED and d is not None]
    return AgentMetrics(
        samples=len(counted), successes=successes, failures=failures, timeouts=timeouts,
        reliability=round((successes + alpha) / (len(counted) + alpha + beta), 6),
        p50_ms=round(statistics.median(durations), 3) if durations else None,
        window=window, prior=(alpha, beta),
    )


async def agent_metrics(session: AsyncSession, agent_ids: list[uuid.UUID], *, window: int | None = None,
                        alpha: float | None = None, beta: float | None = None) -> dict[uuid.UUID, AgentMetrics]:
    window = window or settings.SELECTION_HISTORY_WINDOW
    alpha = settings.SELECTION_PRIOR_ALPHA if alpha is None else alpha
    beta = settings.SELECTION_PRIOR_BETA if beta is None else beta
    result: dict[uuid.UUID, AgentMetrics] = {}
    for agent_id in agent_ids:
        # fetch a little more than the window so excluded rows don't shrink it
        stmt = (select(TaskAttemptRow.state, TaskAttemptRow.error, TaskAttemptRow.duration_ms)
                .where(TaskAttemptRow.agent_id == agent_id, TaskAttemptRow.state.in_(_COUNTED),
                       TaskAttemptRow.finished_at.is_not(None))
                .order_by(TaskAttemptRow.started_at.desc(), TaskAttemptRow.attempt_no.desc())
                .limit(window * 2))
        rows = [tuple(r) for r in (await session.execute(stmt)).all()]
        result[agent_id] = summarise(rows, window=window, alpha=alpha, beta=beta)
    return result
