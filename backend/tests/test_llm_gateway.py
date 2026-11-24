"""Model gateway (Stage 6): provider adapters over mocked HTTP, gateway retries/validation/usage, API."""
from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core.errors import EAOSError, ErrorCode
from app.llm import gateway as gateway_mod
from app.llm.gateway import LLMGateway, build_gateway, get_llm_gateway
from app.llm.providers import OllamaProvider, OpenAICompatibleProvider
from app.main import app


class Verdict(BaseModel):
    label: str
    score: float


def ollama_reply(content: str, tin=11, tout=7, status=200):
    return httpx.Response(status, json={"model": "qwen2.5:7b", "message": {"role": "assistant", "content": content},
                                        "prompt_eval_count": tin, "eval_count": tout})


def scripted(*responses):
    """MockTransport returning the given responses (or raising exceptions) in order; records requests."""
    seen: list[httpx.Request] = []
    queue = list(responses)

    def handler(request: httpx.Request):
        seen.append(request)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), seen


def make_gateway(client, **kw):
    usage: list[dict] = []
    sleeps: list[float] = []

    async def record(**fields):
        usage.append(fields)

    async def sleep(d):
        sleeps.append(d)

    gw = LLMGateway({"ollama": OllamaProvider("http://ollama.test", "qwen2.5:7b", client=client)},
                    default_provider="ollama", unavailable={"cloud": "LLM_CLOUD_API_KEY is not set (local-only mode)"},
                    record_usage=record, sleep=sleep, **kw)
    return gw, usage, sleeps


# ------------------------------------------------------------------ providers
async def test_ollama_sends_schema_as_format_and_reads_token_counts():
    client, seen = scripted(ollama_reply('{"label": "anomaly", "score": 0.9}'))
    p = OllamaProvider("http://ollama.test/", "qwen2.5:7b", client=client)
    c = await p.chat([{"role": "user", "content": "x"}], model="qwen2.5:7b", json_schema={"type": "object"},
                     json_mode=True, temperature=0.1, timeout=5)
    body = json.loads(seen[0].content)
    assert seen[0].url == "http://ollama.test/api/chat"
    assert body["format"] == {"type": "object"} and body["stream"] is False and body["options"]["temperature"] == 0.1
    assert (c.tokens_in, c.tokens_out) == (11, 7)


@pytest.mark.parametrize("failure,retryable", [
    (httpx.Response(503, text="loading"), True),
    (httpx.Response(429, text="slow down"), True),
    (httpx.Response(404, text="model not found"), False),
    (httpx.ConnectError("refused"), True),
    (httpx.ReadTimeout("slow"), True),
])
async def test_provider_failures_are_classified(failure, retryable):
    client, _ = scripted(failure)
    p = OllamaProvider("http://ollama.test", "m", client=client)
    with pytest.raises(EAOSError) as exc:
        await p.chat([{"role": "user", "content": "x"}], model="m", json_schema=None, json_mode=False,
                     temperature=0, timeout=1)
    assert exc.value.code == ErrorCode.PROVIDER_UNAVAILABLE and exc.value.retryable is retryable


async def test_cloud_provider_uses_bearer_json_mode_and_prices():
    reply = {"model": "gpt-x", "choices": [{"message": {"content": "{}"}}],
             "usage": {"prompt_tokens": 1000, "completion_tokens": 500}}
    client, seen = scripted(httpx.Response(200, json=reply))
    p = OpenAICompatibleProvider("https://api.test/v1", "sk-test", "gpt-x", price_in_per_mtok=1.0,
                                 price_out_per_mtok=4.0, client=client)
    c = await p.chat([{"role": "user", "content": "x"}], model="gpt-x", json_schema=None, json_mode=True,
                     temperature=0, timeout=5)
    assert seen[0].headers["authorization"] == "Bearer sk-test"
    assert json.loads(seen[0].content)["response_format"] == {"type": "json_object"}
    assert p.cost_usd(c.tokens_in, c.tokens_out) == 0.003  # 1000*1 + 500*4 per million
    unpriced = OpenAICompatibleProvider("https://api.test/v1", "k", "m", client=client)
    assert unpriced.cost_usd(1000, 500) is None  # never guessed


async def test_ollama_health_reports_model_availability():
    tags = httpx.Response(200, json={"models": [{"name": "llama3:latest"}, {"name": "qwen2.5:7b"}]})
    client, _ = scripted(tags, tags, httpx.ConnectError("down"))
    assert (await OllamaProvider("http://o", "qwen2.5:7b", client=client).health())["ok"] is True
    missing = await OllamaProvider("http://o", "mistral", client=client).health()
    assert missing["ok"] is False and missing["default_model_available"] is False
    down = await OllamaProvider("http://o", "qwen2.5:7b", client=client).health()
    assert down["ok"] is False and "ConnectError" in down["error"]


# -------------------------------------------------------------------- gateway
async def test_valid_structured_reply_first_time():
    client, seen = scripted(ollama_reply('{"label": "anomaly", "score": 0.9}'))
    gw, usage, _ = make_gateway(client)
    r = await gw.generate([{"role": "user", "content": "classify"}], schema=Verdict, purpose="test")
    assert r.parsed == Verdict(label="anomaly", score=0.9) and r.attempts == 1
    assert (r.tokens_in, r.tokens_out, r.cost_usd) == (11, 7, 0.0)
    first = json.loads(seen[0].content)["messages"][0]
    assert first["role"] == "system" and "JSON Schema" in first["content"]
    assert len(usage) == 1 and usage[0]["succeeded"] is True and usage[0]["purpose"] == "test"


async def test_invalid_reply_is_fed_back_and_retried():
    client, seen = scripted(ollama_reply("sure! here you go", tin=5, tout=3),
                            ollama_reply('{"label": "ok"}', tin=6, tout=2),
                            ollama_reply('{"label": "ok", "score": 0.1}', tin=8, tout=4))
    gw, usage, sleeps = make_gateway(client)
    r = await gw.generate([{"role": "user", "content": "x"}], schema=Verdict)
    assert r.attempts == 3 and r.parsed.score == 0.1
    assert (r.tokens_in, r.tokens_out) == (19, 9)  # every call that consumed tokens is counted
    assert [u["succeeded"] for u in usage] == [False, False, True]
    assert "failed validation" in usage[0]["error"]
    last_msgs = json.loads(seen[2].content)["messages"]
    assert last_msgs[-1]["role"] == "user" and "invalid" in last_msgs[-1]["content"]
    assert sleeps == []  # validation retries need no backoff


async def test_transport_failures_back_off_then_succeed():
    client, _ = scripted(httpx.Response(503), httpx.ConnectError("refused"), ollama_reply('{"a": 1}'))
    gw, usage, sleeps = make_gateway(client)
    r = await gw.generate([{"role": "user", "content": "x"}], json_mode=True)
    assert r.parsed == {"a": 1} and r.attempts == 3 and len(sleeps) == 2
    assert (r.tokens_in, r.tokens_out) == (11, 7)  # failed transport calls consumed nothing
    assert [u["succeeded"] for u in usage] == [False, False, True] and usage[0]["tokens_in"] is None


async def test_non_retryable_failure_stops_immediately():
    client, _ = scripted(httpx.Response(404, text="model 'nope' not found"))
    gw, usage, sleeps = make_gateway(client)
    with pytest.raises(EAOSError) as exc:
        await gw.generate([{"role": "user", "content": "x"}], model="nope")
    assert exc.value.code == ErrorCode.PROVIDER_UNAVAILABLE and "after 1 call" in exc.value.message
    assert len(usage) == 1 and sleeps == []


async def test_exhausted_validation_raises_output_validation_failed():
    client, _ = scripted(*[ollama_reply("[1, 2]")] * 2)
    gw, usage, _ = make_gateway(client, max_attempts=2)
    with pytest.raises(EAOSError) as exc:
        await gw.generate([{"role": "user", "content": "x"}], json_mode=True)
    assert exc.value.code == ErrorCode.OUTPUT_VALIDATION_FAILED and len(usage) == 2


async def test_unconfigured_cloud_is_refused_with_reason():
    gw, _, _ = make_gateway(scripted()[0])
    with pytest.raises(EAOSError) as exc:
        await gw.generate([{"role": "user", "content": "x"}], provider="cloud")
    assert exc.value.retryable is False and "LLM_CLOUD_API_KEY" in exc.value.message


async def test_usage_recording_failure_does_not_break_generation():
    client, _ = scripted(ollama_reply("plain text"))

    async def broken(**_):
        raise RuntimeError("db down")

    gw = LLMGateway({"ollama": OllamaProvider("http://o", "m", client=client)}, default_provider="ollama",
                    record_usage=broken)
    assert (await gw.generate([{"role": "user", "content": "hi"}])).text == "plain text"


def test_default_build_is_local_only_without_cloud_key(monkeypatch):
    monkeypatch.setattr(gateway_mod.settings, "LLM_CLOUD_API_KEY", None)
    gw = build_gateway()
    assert list(gw.providers) == ["ollama"] and gw.default_provider == "ollama"
    assert "local-only" in gw.unavailable["cloud"]


# ------------------------------------------------------------------------ API
@pytest.fixture
def client_with(db_engine):
    """App with the gateway's HTTP layer mocked; usage is written to the real test database."""
    def factory(*responses):
        http, seen = scripted(*responses)
        gw = LLMGateway({"ollama": OllamaProvider("http://ollama.test", "qwen2.5:7b", client=http)},
                        default_provider="ollama", unavailable={"cloud": "LLM_CLOUD_API_KEY is not set"})
        app.dependency_overrides[get_llm_gateway] = lambda: gw
        return TestClient(app)
    yield factory
    app.dependency_overrides.pop(get_llm_gateway, None)


@pytest.mark.db
def test_chat_endpoint_records_usage_in_postgres(client_with):
    with client_with(ollama_reply("not json"), ollama_reply('{"answer": 42}')) as c:
        res = c.post("/api/v1/llm/chat", json={"messages": [{"role": "user", "content": "q"}], "json_mode": True})
        assert res.status_code == 200
        body = res.json()
        assert body["parsed"] == {"answer": 42} and body["attempts"] == 2
        assert body["findings_kind"] == "model_generated"
        usage = c.get("/api/v1/llm/usage").json()
        assert usage["totals"] == [{"provider": "ollama", "model": "qwen2.5:7b", "calls": 2, "failed": 1,
                                    "tokens_in": 22, "tokens_out": 14, "cost_usd": 0.0,
                                    "avg_latency_ms": usage["totals"][0]["avg_latency_ms"]}]
        assert [r["succeeded"] for r in usage["recent"]] == [True, False]


@pytest.mark.db
def test_chat_errors_map_to_http_status(client_with):
    with client_with(httpx.Response(503), httpx.Response(503), httpx.Response(503)) as c:
        assert c.post("/api/v1/llm/chat", json={"messages": [{"role": "user", "content": "q"}],
                                                "provider": "cloud"}).status_code == 503
        assert c.post("/api/v1/llm/chat", json={"messages": []}).status_code == 422
        health = c.get("/api/v1/llm/health").json()
        assert health["providers"]["cloud"] == {"configured": False, "ok": False, "reason": "LLM_CLOUD_API_KEY is not set"}
