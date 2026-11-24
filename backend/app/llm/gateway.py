"""Model gateway (architecture §5, D-08).

``generate`` sends a chat to one provider and returns an ``LLMResult``. With a
Pydantic ``schema`` the reply must parse as JSON *and* validate against it;
an invalid reply is retried with the validation error fed back to the model.
Transport failures classified retryable are retried with backoff. Every
provider call — successful, failed, or rejected by validation — writes one
``llm_usage`` row, so usage reflects what was actually spent.

Local-only by default: the cloud provider exists only if ``LLM_CLOUD_API_KEY``
is set. Asking for an unconfigured provider fails clearly; there is no silent
fallback to a different model, because that would change who produced the text.
"""
from __future__ import annotations

import asyncio
import json
import random
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from app.contracts.agent import RetryPolicy
from app.core.backoff import backoff_delay
from app.core.config import settings
from app.core.errors import EAOSError, ErrorCode
from app.core.logging import get_logger
from app.llm.providers import Completion, OllamaProvider, OpenAICompatibleProvider, Provider
from app.telemetry import otel

logger = get_logger(__name__)

UsageRecorder = Callable[..., Awaitable[None]]
GATEWAY_RETRY = RetryPolicy(max_attempts=3, base_delay_s=1.0, max_delay_s=8.0)


@dataclass
class LLMResult:
    text: str
    parsed: Any  # schema instance, dict (json_mode) or None
    provider: str
    model: str
    attempts: int
    tokens_in: int | None  # summed over all calls made for this result
    tokens_out: int | None
    cost_usd: float | None
    latency_ms: float
    calls: list[dict[str, Any]] = field(default_factory=list)


def _schema_instruction(schema: dict) -> dict[str, str]:
    return {"role": "system", "content": "Reply with a single JSON object only, no prose, that validates "
                                         f"against this JSON Schema:\n{json.dumps(schema)}"}


def _sum(values: list[int | None]) -> int | None:
    return None if any(v is None for v in values) else sum(v for v in values if v is not None)


async def _record_usage_in_db(**fields: Any) -> None:
    from app.db.models import LLMUsageRow
    from app.db.session import get_sessionmaker
    async with get_sessionmaker()() as s:
        s.add(LLMUsageRow(**fields))
        await s.commit()


class LLMGateway:
    def __init__(self, providers: dict[str, Provider], *, default_provider: str,
                 unavailable: dict[str, str] | None = None, record_usage: UsageRecorder = _record_usage_in_db,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep, rng: random.Random | None = None,
                 timeout_s: float = 120.0, max_attempts: int = 3):
        self.providers = providers
        self.default_provider = default_provider
        self.unavailable = unavailable or {}  # provider name -> why it is not configured
        self._record = record_usage
        self._sleep = sleep
        self._rng = rng or random.Random()
        self.timeout_s = timeout_s
        self.max_attempts = max_attempts

    def provider(self, name: str | None = None) -> Provider:
        name = name or self.default_provider
        if name in self.providers:
            return self.providers[name]
        reason = self.unavailable.get(name, "unknown provider")
        raise EAOSError(ErrorCode.PROVIDER_UNAVAILABLE, f"provider '{name}' is not available: {reason}",
                        retryable=False)

    async def health(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for name, p in self.providers.items():
            out[name] = {"configured": True, **await p.health()}
        for name, reason in self.unavailable.items():
            out[name] = {"configured": False, "ok": False, "reason": reason}
        return {"default_provider": self.default_provider, "providers": out}

    async def generate(self, messages: list[dict[str, str]], *, schema: type[BaseModel] | None = None,
                       json_mode: bool = False, provider: str | None = None, model: str | None = None,
                       purpose: str = "general", temperature: float = 0.2, timeout: float | None = None,
                       max_attempts: int | None = None, run_id: uuid.UUID | None = None,
                       run_task_id: uuid.UUID | None = None) -> LLMResult:
        with otel.tracer().start_as_current_span("eaos.llm.generate", attributes={
                "gen_ai.system": provider or self.default_provider, "eaos.purpose": purpose}) as span:
            try:
                result = await self._generate(messages, schema=schema, json_mode=json_mode, provider=provider,
                                              model=model, purpose=purpose, temperature=temperature, timeout=timeout,
                                              max_attempts=max_attempts, run_id=run_id, run_task_id=run_task_id)
            except EAOSError as exc:
                span.set_attribute("eaos.error_code", exc.code.value)
                otel.mark(span, False, exc.message[:200])
                raise
            span.set_attributes({"gen_ai.request.model": result.model, "eaos.calls": result.attempts,
                                 "eaos.latency_ms": result.latency_ms})
            if result.tokens_in is not None:
                span.set_attribute("gen_ai.usage.input_tokens", result.tokens_in)
            if result.tokens_out is not None:
                span.set_attribute("gen_ai.usage.output_tokens", result.tokens_out)
            otel.mark(span, True)
            return result

    async def _generate(self, messages: list[dict[str, str]], *, schema: type[BaseModel] | None, json_mode: bool,
                        provider: str | None, model: str | None, purpose: str, temperature: float,
                        timeout: float | None, max_attempts: int | None, run_id: uuid.UUID | None,
                        run_task_id: uuid.UUID | None) -> LLMResult:
        p = self.provider(provider)
        model = model or p.default_model
        if not model:
            raise EAOSError(ErrorCode.INVALID_INPUT, f"no model given and provider '{p.name}' has no default model",
                            retryable=False)
        if not messages:
            raise EAOSError(ErrorCode.INVALID_INPUT, "messages must not be empty", retryable=False)
        json_schema = schema.model_json_schema() if schema is not None else None
        convo = ([_schema_instruction(json_schema)] if json_schema else []) + list(messages)
        attempts_allowed = max_attempts or self.max_attempts
        timeout = timeout or self.timeout_s
        calls: list[dict[str, Any]] = []

        for attempt in range(1, attempts_allowed + 1):
            started = time.perf_counter()
            completion: Completion | None = None
            failure: EAOSError | None = None
            parsed: Any = None
            try:
                completion = await p.chat(convo, model=model, json_schema=json_schema,
                                          json_mode=json_mode or json_schema is not None,
                                          temperature=temperature, timeout=timeout)
            except EAOSError as exc:
                failure = exc
            latency = round((time.perf_counter() - started) * 1000, 3)

            if completion is not None and (json_schema is not None or json_mode):
                try:
                    parsed = self._parse(completion.text, schema)
                except ValueError as exc:  # pydantic ValidationError is a ValueError
                    problem = str(exc)[:600]
                    failure = EAOSError(ErrorCode.OUTPUT_VALIDATION_FAILED,
                                        f"{p.name}/{model}: reply failed validation: {problem}", retryable=True)
                    convo = convo + [{"role": "assistant", "content": completion.text},
                                     {"role": "user", "content": f"That reply was invalid: {problem}. "
                                                                 "Reply again with only the corrected JSON object."}]

            call = {"attempt": attempt, "succeeded": failure is None, "completed": completion is not None,
                    "latency_ms": latency,
                    "tokens_in": completion.tokens_in if completion else None,
                    "tokens_out": completion.tokens_out if completion else None,
                    "error": failure.message if failure else None}
            calls.append(call)
            await self._safe_record(p, model, purpose, call, run_id, run_task_id)

            if failure is None:
                assert completion is not None
                spent = [c for c in calls if c["completed"]]  # transport failures consumed no tokens
                tin = _sum([c["tokens_in"] for c in spent])
                tout = _sum([c["tokens_out"] for c in spent])
                return LLMResult(text=completion.text, parsed=parsed, provider=p.name, model=completion.model,
                                 attempts=attempt, tokens_in=tin, tokens_out=tout, cost_usd=p.cost_usd(tin, tout),
                                 latency_ms=round(sum(c["latency_ms"] for c in calls), 3), calls=calls)

            if not failure.retryable or attempt == attempts_allowed:
                raise EAOSError(failure.code, f"{failure.message} (after {attempt} call(s))",
                                retryable=failure.retryable)
            if completion is None:  # transport failure: back off; a validation failure is retried at once
                await self._sleep(backoff_delay(GATEWAY_RETRY, attempt, self._rng))
        raise AssertionError("unreachable")

    @staticmethod
    def _parse(text: str, schema: type[BaseModel] | None) -> Any:
        raw = json.loads(text)  # JSONDecodeError is a ValueError
        if schema is not None:
            return schema.model_validate(raw)
        if not isinstance(raw, dict):
            raise ValueError("JSON reply is not an object")
        return raw

    async def _safe_record(self, p: Provider, model: str, purpose: str, call: dict, run_id, run_task_id) -> None:
        try:
            await self._record(run_id=run_id, run_task_id=run_task_id, provider=p.name, model=model, purpose=purpose,
                               tokens_in=call["tokens_in"], tokens_out=call["tokens_out"],
                               cost_usd=p.cost_usd(call["tokens_in"], call["tokens_out"]),
                               latency_ms=call["latency_ms"], succeeded=call["succeeded"], error=call["error"])
        except Exception as exc:  # noqa: BLE001 — accounting must not break generation; it is logged
            logger.warning("llm usage not recorded", extra={"error": f"{type(exc).__name__}: {exc}"})

    async def aclose(self) -> None:
        for p in self.providers.values():
            close = getattr(p, "aclose", None)
            if close:
                await close()


def build_gateway() -> LLMGateway:
    providers: dict[str, Provider] = {
        "ollama": OllamaProvider(settings.OLLAMA_BASE_URL, settings.OLLAMA_MODEL),
    }
    unavailable: dict[str, str] = {}
    if settings.LLM_CLOUD_API_KEY is not None and settings.LLM_CLOUD_API_KEY.get_secret_value():
        providers["cloud"] = OpenAICompatibleProvider(
            settings.LLM_CLOUD_BASE_URL, settings.LLM_CLOUD_API_KEY.get_secret_value(), settings.LLM_CLOUD_MODEL,
            price_in_per_mtok=settings.LLM_CLOUD_PRICE_IN_PER_MTOK,
            price_out_per_mtok=settings.LLM_CLOUD_PRICE_OUT_PER_MTOK)
    else:
        unavailable["cloud"] = "LLM_CLOUD_API_KEY is not set (local-only mode)"
    default = settings.LLM_DEFAULT_PROVIDER
    if default not in providers:
        logger.warning("default LLM provider not configured; using ollama", extra={"requested": default})
        default = "ollama"
    return LLMGateway(providers, default_provider=default, unavailable=unavailable,
                      timeout_s=settings.LLM_TIMEOUT_S, max_attempts=settings.LLM_MAX_ATTEMPTS)


_gateway: LLMGateway | None = None


def get_llm_gateway() -> LLMGateway:
    """Process-wide gateway (FastAPI dependency; tests override it)."""
    global _gateway
    if _gateway is None:
        _gateway = build_gateway()
    return _gateway


async def close_llm_gateway() -> None:
    global _gateway
    if _gateway is not None:
        await _gateway.aclose()
    _gateway = None
