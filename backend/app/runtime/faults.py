"""Fault injection for agent instances (D-32): an operator tool for testing routing and failover.

An operator can make one agent instance fail a share of its attempts and/or answer more slowly, the way chaos
engineering tools degrade one replica of a service. Nothing is injected unless someone sets it (API or study).

Injected failures are real failed attempts of that instance (they count in its reliability, which is the point),
but they are always labelled: the attempt error carries ``"injected": true`` and the message says the fault was
simulated, so they can never be mistaken for, or reported as, genuine agent failures.
"""
from __future__ import annotations

import random
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

from app.core.errors import EAOSError, ErrorCode


@dataclass(frozen=True)
class FaultSpec:
    failure_rate: float = 0.0  # share of attempts that fail, 0..1
    latency_ms: float = 0.0  # added before every attempt
    set_by: str | None = None
    set_at: str | None = None

    def as_dict(self) -> dict:
        return asdict(self)


class InjectedFault(EAOSError):
    """A simulated failure (retryable, attributable to the instance)."""

    def __init__(self, agent_key: str, rate: float):
        super().__init__(ErrorCode.AGENT_ERROR,
                         f"simulated fault injected into {agent_key} (failure rate {rate:.0%})", retryable=True)


class FaultInjector:
    def __init__(self, rng: random.Random | None = None):
        self._specs: dict[str, FaultSpec] = {}
        self._rng = rng or random.Random()
        self._lock = threading.Lock()

    def set(self, agent_key: str, *, failure_rate: float = 0.0, latency_ms: float = 0.0,
            set_by: str | None = None) -> FaultSpec:
        if not 0.0 <= failure_rate <= 1.0:
            raise EAOSError(ErrorCode.INVALID_INPUT, "failure_rate must be between 0 and 1")
        if not 0.0 <= latency_ms <= 60_000:
            raise EAOSError(ErrorCode.INVALID_INPUT, "latency_ms must be between 0 and 60000")
        spec = FaultSpec(failure_rate, latency_ms, set_by, datetime.now(timezone.utc).isoformat())
        with self._lock:
            if failure_rate == 0 and latency_ms == 0:
                self._specs.pop(agent_key, None)
            else:
                self._specs[agent_key] = spec
        return spec

    def clear(self, agent_key: str | None = None) -> None:
        with self._lock:
            if agent_key is None:
                self._specs.clear()
            else:
                self._specs.pop(agent_key, None)

    def get(self, agent_key: str) -> FaultSpec | None:
        return self._specs.get(agent_key)

    def all(self) -> dict[str, FaultSpec]:
        return dict(self._specs)

    def draw(self, agent_key: str) -> tuple[float, bool, FaultSpec | None]:
        """(seconds to delay, whether this attempt fails, the spec) for one attempt."""
        spec = self._specs.get(agent_key)
        if spec is None:
            return 0.0, False, None
        with self._lock:
            fail = spec.failure_rate > 0 and self._rng.random() < spec.failure_rate
        return spec.latency_ms / 1000.0, fail, spec


fault_injector = FaultInjector()
