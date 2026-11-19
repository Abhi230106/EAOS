"""Agent contract and standard result envelope.

Every agent declares an ``AgentContract``; the registry persists it and the
selector filters on it. Every execution returns an ``AgentResult``. Wiring into
the registry and runtime happens in Stages 3–4.
"""
from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.contracts.enums import FindingsKind, RuntimeType
from app.core.errors import RETRYABLE_BY_DEFAULT, ErrorCode

_IDENT = re.compile(r"^[a-z][a-z0-9_\-]*$")
_SEMVER = re.compile(r"^\d+\.\d+\.\d+$")


class RetryPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_attempts: int = Field(default=3, ge=1, le=10)
    base_delay_s: float = Field(default=0.5, gt=0)
    max_delay_s: float = Field(default=10.0, gt=0)
    jitter: bool = True

    @model_validator(mode="after")
    def _check_bounds(self) -> "RetryPolicy":
        if self.max_delay_s < self.base_delay_s:
            raise ValueError("max_delay_s must be >= base_delay_s")
        return self


class AgentContract(BaseModel):
    model_config = ConfigDict(frozen=True)

    agent_id: str
    name: str = Field(min_length=1)
    version: str = "1.0.0"
    description: str = ""
    capabilities: tuple[str, ...] = Field(min_length=1)
    input_schema: dict[str, Any] = Field(default_factory=lambda: {"type": "object"})
    output_schema: dict[str, Any] = Field(default_factory=lambda: {"type": "object"})
    runtime_type: RuntimeType = RuntimeType.PYTHON
    max_concurrency: int = Field(default=1, ge=1, le=64)
    timeout_s: float = Field(default=60.0, gt=0, le=3600)
    retry_policy: RetryPolicy = Field(default_factory=RetryPolicy)
    permitted_tools: tuple[str, ...] = ()
    cost_hint: float = Field(default=0.0, ge=0.0, description="Relative cost per call, for ranking")

    @field_validator("agent_id")
    @classmethod
    def _valid_id(cls, value: str) -> str:
        if not _IDENT.match(value):
            raise ValueError("agent_id must be lowercase letters, digits, '_' or '-'")
        return value

    @field_validator("version")
    @classmethod
    def _valid_version(cls, value: str) -> str:
        if not _SEMVER.match(value):
            raise ValueError("version must be MAJOR.MINOR.PATCH")
        return value

    @field_validator("capabilities", "permitted_tools")
    @classmethod
    def _unique_identifiers(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        for item in values:
            if not _IDENT.match(item):
                raise ValueError(f"invalid identifier '{item}'")
        if len(set(values)) != len(values):
            raise ValueError("duplicate entries are not allowed")
        return values


class AgentError(BaseModel):
    code: ErrorCode
    message: str
    retryable: bool | None = None

    @model_validator(mode="after")
    def _default_retryable(self) -> "AgentError":
        if self.retryable is None:
            self.retryable = self.code in RETRYABLE_BY_DEFAULT
        return self


class ExecutionMetrics(BaseModel):
    duration_ms: float | None = Field(default=None, ge=0)
    tokens_in: int | None = Field(default=None, ge=0)
    tokens_out: int | None = Field(default=None, ge=0)
    cost_usd: float | None = Field(default=None, ge=0)


class AgentResult(BaseModel):
    """Envelope every agent execution returns. Success requires output, failure requires error."""

    succeeded: bool
    output: dict[str, Any] | None = None
    findings_kind: FindingsKind = FindingsKind.COMPUTED
    metrics: ExecutionMetrics = Field(default_factory=ExecutionMetrics)
    error: AgentError | None = None

    @model_validator(mode="after")
    def _consistent(self) -> "AgentResult":
        if self.succeeded and self.error is not None:
            raise ValueError("a successful result cannot carry an error")
        if self.succeeded and self.output is None:
            raise ValueError("a successful result must include output")
        if not self.succeeded and self.error is None:
            raise ValueError("a failed result must include an error")
        return self

    @classmethod
    def ok(cls, output: dict[str, Any], *, findings_kind: FindingsKind = FindingsKind.COMPUTED,
           metrics: ExecutionMetrics | None = None) -> "AgentResult":
        return cls(succeeded=True, output=output, findings_kind=findings_kind,
                   metrics=metrics or ExecutionMetrics())

    @classmethod
    def fail(cls, code: ErrorCode, message: str, *, retryable: bool | None = None) -> "AgentResult":
        return cls(succeeded=False, error=AgentError(code=code, message=message, retryable=retryable))
