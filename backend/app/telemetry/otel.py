"""OpenTelemetry tracing (Stage 9, D-21).

One trace per run::

    eaos.run                       run id, planner, task count, final state
      eaos.task  (one per task)    task key, capabilities, final state
        eaos.select                eligible / rejected counts, chosen agent, score
        eaos.attempt (per attempt) agent, attempt no, timeout, outcome, duration
          eaos.llm.generate        provider, model, purpose, calls, tokens (gen_ai.*)
    eaos.plan                      planner requested/used, rounds, fallback

Exporter from ``OTEL_EXPORTER``: ``none`` (default; spans are created and
dropped, so the code path is always exercised), ``console``, or ``otlp``
(OTLP/HTTP; endpoint from the standard ``OTEL_EXPORTER_OTLP_ENDPOINT``, default
http://localhost:4318). The provider is owned by this module rather than set
globally, so tests can swap in an in-memory exporter.
"""
from __future__ import annotations

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor, ConsoleSpanExporter, SimpleSpanProcessor, SpanExporter,
)
from opentelemetry.trace import Status, StatusCode

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)
_provider: TracerProvider | None = None


def configure(exporter: str | None = None, *, span_exporter: SpanExporter | None = None) -> TracerProvider:
    """(Re)build the tracer provider. ``span_exporter`` (tests) is attached with a synchronous processor."""
    global _provider
    if _provider is not None:
        _provider.shutdown()
    provider = TracerProvider(resource=Resource.create({"service.name": settings.OTEL_SERVICE_NAME}))
    kind = exporter or settings.OTEL_EXPORTER
    if span_exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(span_exporter))
    elif kind == "console":
        provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))
    elif kind == "otlp":
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    _provider = provider
    logger.info("tracing configured", extra={"exporter": "custom" if span_exporter else kind})
    return provider


def tracer() -> trace.Tracer:
    if _provider is None:
        configure()
    assert _provider is not None
    return _provider.get_tracer("eaos")


def shutdown() -> None:
    global _provider
    if _provider is not None:
        _provider.shutdown()  # flushes batch processors
    _provider = None


def trace_id_hex(span: trace.Span) -> str | None:
    ctx = span.get_span_context()
    return format(ctx.trace_id, "032x") if ctx.is_valid else None


def mark(span: trace.Span, ok: bool, description: str | None = None) -> None:
    span.set_status(Status(StatusCode.OK) if ok else Status(StatusCode.ERROR, description))
