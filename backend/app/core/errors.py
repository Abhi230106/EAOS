"""Standardised error codes shared by the runtime, agents and API."""
from enum import Enum


class ErrorCode(str, Enum):
    # Input / contract problems — not retryable
    INVALID_INPUT = "INVALID_INPUT"
    OUTPUT_VALIDATION_FAILED = "OUTPUT_VALIDATION_FAILED"
    TOOL_NOT_PERMITTED = "TOOL_NOT_PERMITTED"
    # Planning / routing — not retryable
    INVALID_PLAN = "INVALID_PLAN"
    NO_ELIGIBLE_AGENT = "NO_ELIGIBLE_AGENT"
    # Execution — retryable by default
    TIMEOUT = "TIMEOUT"
    AGENT_ERROR = "AGENT_ERROR"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    # Lifecycle
    CANCELLED = "CANCELLED"
    DEPENDENCY_FAILED = "DEPENDENCY_FAILED"
    INVALID_STATE_TRANSITION = "INVALID_STATE_TRANSITION"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    UNAUTHORIZED = "UNAUTHORIZED"
    RATE_LIMITED = "RATE_LIMITED"
    DATABASE_UNAVAILABLE = "DATABASE_UNAVAILABLE"
    INTERNAL = "INTERNAL"


RETRYABLE_BY_DEFAULT: frozenset[ErrorCode] = frozenset(
    {ErrorCode.TIMEOUT, ErrorCode.AGENT_ERROR, ErrorCode.PROVIDER_UNAVAILABLE}
)


class EAOSError(Exception):
    """Base exception carrying a stable error code."""

    def __init__(self, code: ErrorCode, message: str, *, retryable: bool | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = code in RETRYABLE_BY_DEFAULT if retryable is None else retryable
