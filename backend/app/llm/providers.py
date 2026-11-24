"""LLM provider adapters over httpx (D-08): Ollama and any OpenAI-compatible endpoint.

Adapters only translate requests and classify failures. Retries, schema
validation and usage accounting live in ``gateway.py``.

Failure classification (``EAOSError``):
* connection errors, timeouts, HTTP 408/429/5xx -> PROVIDER_UNAVAILABLE, retryable
* other HTTP 4xx (bad key, unknown model, bad request) -> PROVIDER_UNAVAILABLE, not retryable
* a 2xx body that lacks the expected fields -> OUTPUT_VALIDATION_FAILED, not retryable
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app.core.errors import EAOSError, ErrorCode

RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}


@dataclass(frozen=True)
class Completion:
    text: str
    tokens_in: int | None
    tokens_out: int | None
    model: str


class Provider(Protocol):
    name: str
    default_model: str | None

    async def chat(self, messages: list[dict[str, str]], *, model: str, json_schema: dict | None,
                   json_mode: bool, temperature: float, timeout: float) -> Completion: ...

    async def health(self) -> dict[str, Any]: ...

    def cost_usd(self, tokens_in: int | None, tokens_out: int | None) -> float | None: ...


def _raise_for(provider: str, exc: Exception | None = None, response: httpx.Response | None = None) -> None:
    if exc is not None:
        raise EAOSError(ErrorCode.PROVIDER_UNAVAILABLE, f"{provider}: {type(exc).__name__}: {exc}",
                        retryable=True) from exc
    assert response is not None
    if response.is_success:
        return
    detail = response.text[:300].strip()
    raise EAOSError(ErrorCode.PROVIDER_UNAVAILABLE, f"{provider}: HTTP {response.status_code}: {detail}",
                    retryable=response.status_code in RETRYABLE_STATUS)


async def _post(client: httpx.AsyncClient, provider: str, url: str, body: dict, timeout: float,
                headers: dict | None = None) -> dict:
    try:
        response = await client.post(url, json=body, timeout=timeout, headers=headers)
    except httpx.HTTPError as exc:
        _raise_for(provider, exc=exc)
    _raise_for(provider, response=response)
    try:
        return response.json()
    except ValueError as exc:
        raise EAOSError(ErrorCode.OUTPUT_VALIDATION_FAILED, f"{provider}: response is not JSON",
                        retryable=False) from exc


class OllamaProvider:
    """Local models via Ollama's ``/api/chat`` (non-streaming)."""

    name = "ollama"

    def __init__(self, base_url: str, default_model: str | None, client: httpx.AsyncClient | None = None):
        self.base_url = base_url.rstrip("/")
        self.default_model = default_model
        self._client = client or httpx.AsyncClient()

    async def chat(self, messages, *, model, json_schema, json_mode, temperature, timeout) -> Completion:
        body: dict[str, Any] = {"model": model, "messages": messages, "stream": False,
                                "options": {"temperature": temperature}}
        if json_schema is not None:
            body["format"] = json_schema  # structured outputs: decoding constrained to the schema
        elif json_mode:
            body["format"] = "json"
        data = await _post(self._client, self.name, f"{self.base_url}/api/chat", body, timeout)
        try:
            text = data["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise EAOSError(ErrorCode.OUTPUT_VALIDATION_FAILED, "ollama: response has no message.content",
                            retryable=False) from exc
        return Completion(text, data.get("prompt_eval_count"), data.get("eval_count"), data.get("model", model))

    async def health(self) -> dict[str, Any]:
        try:
            response = await self._client.get(f"{self.base_url}/api/tags", timeout=5)
            response.raise_for_status()
            models = sorted(m["name"] for m in response.json().get("models", []))
        except Exception as exc:  # noqa: BLE001 — health reports, never raises
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        has_default = self.default_model in models if self.default_model else None
        return {"ok": bool(has_default) if self.default_model else True, "models": models,
                "default_model": self.default_model, "default_model_available": has_default}

    def cost_usd(self, tokens_in, tokens_out) -> float | None:
        return 0.0  # runs on local hardware; no metered price

    async def aclose(self) -> None:
        await self._client.aclose()


class OpenAICompatibleProvider:
    """Cloud chat-completions API (OpenAI schema). Only constructed when an API key is configured."""

    name = "cloud"

    def __init__(self, base_url: str, api_key: str, default_model: str | None, *,
                 price_in_per_mtok: float | None = None, price_out_per_mtok: float | None = None,
                 client: httpx.AsyncClient | None = None):
        self.base_url = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self.default_model = default_model
        self._price = (price_in_per_mtok, price_out_per_mtok)
        self._client = client or httpx.AsyncClient()

    async def chat(self, messages, *, model, json_schema, json_mode, temperature, timeout) -> Completion:
        body: dict[str, Any] = {"model": model, "messages": messages, "temperature": temperature}
        if json_schema is not None or json_mode:
            body["response_format"] = {"type": "json_object"}  # widest-supported JSON mode
        data = await _post(self._client, self.name, f"{self.base_url}/chat/completions", body, timeout,
                           headers=self._headers)
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise EAOSError(ErrorCode.OUTPUT_VALIDATION_FAILED, "cloud: response has no choices[0].message.content",
                            retryable=False) from exc
        usage = data.get("usage") or {}
        return Completion(text or "", usage.get("prompt_tokens"), usage.get("completion_tokens"),
                          data.get("model", model))

    async def health(self) -> dict[str, Any]:
        try:
            response = await self._client.get(f"{self.base_url}/models", headers=self._headers, timeout=10)
            response.raise_for_status()
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}
        return {"ok": True, "default_model": self.default_model}

    def cost_usd(self, tokens_in, tokens_out) -> float | None:
        p_in, p_out = self._price
        if p_in is None or p_out is None or tokens_in is None or tokens_out is None:
            return None  # unknown price -> NULL, never an invented number
        return round((tokens_in * p_in + tokens_out * p_out) / 1_000_000, 6)

    async def aclose(self) -> None:
        await self._client.aclose()
