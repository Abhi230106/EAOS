"""Structured logging on the standard library (no extra dependency).

``bind_log_context(run_id=..., task_id=...)`` attaches identifiers to every log
record emitted in the current asyncio task, so concurrent runs stay separable.
Output is human-readable text by default, or one JSON object per line when
``LOG_FORMAT=json``.
"""
from __future__ import annotations

import contextvars
import json
import logging
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

_log_context: contextvars.ContextVar[dict[str, Any]] = contextvars.ContextVar(
    "eaos_log_context", default={}
)

_RESERVED = set(vars(logging.makeLogRecord({})).keys()) | {"message", "asctime"}


class _ContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.eaos_context = dict(_log_context.get())
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        payload.update(getattr(record, "eaos_context", {}))
        for key, value in record.__dict__.items():
            if key not in _RESERVED and key != "eaos_context":
                payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


class TextFormatter(logging.Formatter):
    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)-7s %(name)s: %(message)s")

    def format(self, record: logging.LogRecord) -> str:
        base = super().format(record)
        ctx = getattr(record, "eaos_context", {})
        extras = {
            k: v for k, v in record.__dict__.items() if k not in _RESERVED and k != "eaos_context"
        }
        fields = {**ctx, **extras}
        if fields:
            base += " " + " ".join(f"{k}={v}" for k, v in fields.items())
        return base


def configure_logging(level: str = "INFO", fmt: str = "text") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter() if fmt == "json" else TextFormatter())
    handler.addFilter(_ContextFilter())

    root = logging.getLogger("eaos")
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
    root.propagate = False


def get_logger(name: str) -> logging.Logger:
    """Return a logger under the ``eaos`` namespace, e.g. ``get_logger(__name__)``."""
    suffix = name.removeprefix("app.") if name.startswith("app.") else name
    return logging.getLogger(f"eaos.{suffix}")


@contextmanager
def bind_log_context(**fields: Any) -> Iterator[None]:
    token = _log_context.set({**_log_context.get(), **fields})
    try:
        yield
    finally:
        _log_context.reset(token)
