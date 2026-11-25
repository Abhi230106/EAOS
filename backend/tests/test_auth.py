"""API-key authentication (D-12, D-28): parsing, production guard, REST + WebSocket enforcement, throttling."""
from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from starlette.websockets import WebSocketDisconnect

from app.core import config
from app.core.auth import key_store
from app.core.config import Settings, settings
from app.core.keys import parse_keys
from app.main import app

CI_KEY = "ci-" + "k" * 30
ALICE_KEY = "alice-" + "a" * 30


# ------------------------------------------------------------------ parsing / settings
def test_parse_keys_labels_and_validation():
    keys = parse_keys(f"ci={CI_KEY}, {ALICE_KEY}")
    assert set(keys) == {"ci", "key-2"} and all(len(d) == 32 for d in keys.values())  # only SHA-256 digests kept
    with pytest.raises(ValueError, match="shorter"):
        parse_keys("x=short")
    with pytest.raises(ValueError, match="duplicate"):
        parse_keys(f"a={CI_KEY},a={ALICE_KEY}")
    assert parse_keys("") == {} and parse_keys(None) == {}


def test_the_example_placeholder_key_is_rejected():
    """Found by the fresh-clone check: the .env.example placeholder was long enough to be accepted."""
    example = Path(__file__).resolve().parents[2] / ".env.example"
    line = next(l for l in example.read_text(encoding="utf-8").splitlines() if l.startswith("EAOS_API_KEYS="))
    with pytest.raises(ValueError, match="example placeholder"):
        parse_keys(line.split("=", 1)[1])
    with pytest.raises(ValidationError, match="example placeholder") as exc:
        Settings(_env_file=None, ENVIRONMENT="production", EAOS_API_KEYS="admin=CHANGE-ME-" + "x" * 30)
    assert "x" * 30 not in str(exc.value)  # settings errors never echo the input (raw env string here)


def test_production_refuses_to_start_without_keys():
    with pytest.raises(ValidationError, match="EAOS_API_KEYS must be set"):
        Settings(_env_file=None, ENVIRONMENT="production")
    ok = Settings(_env_file=None, ENVIRONMENT="production", API_KEYS=SecretStr(f"ci={CI_KEY}"))
    assert ok.API_KEYS is not None
    assert "k" * 30 not in repr(ok)  # the key is a SecretStr, never printed


# ------------------------------------------------------------------ REST
@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setattr(settings, "API_KEYS", SecretStr(f"ci={CI_KEY},alice={ALICE_KEY}"))
    key_store.reset()
    yield
    key_store.reset()


@pytest.fixture
def client(db_engine):
    with TestClient(app) as c:
        yield c


@pytest.mark.db
def test_auth_disabled_by_default_in_development(client):
    assert client.get("/api/v1/auth/status").json()["auth_required"] is False
    assert client.get("/api/v1/agents").status_code == 200
    assert client.get("/api/v1/auth/whoami").json() == {"principal": "anonymous (auth disabled)", "authenticated": False}


@pytest.mark.db
def test_rest_requires_a_valid_key(client, keys):
    res = client.get("/api/v1/agents")
    assert res.status_code == 401 and res.headers["WWW-Authenticate"] == "Bearer"
    assert res.json() == {"error": {"code": "UNAUTHORIZED", "message": "API key required"}}
    assert client.get("/api/v1/agents", headers={"X-API-Key": "wrong-" + "x" * 30}).status_code == 401
    assert client.get("/api/v1/agents", headers={"X-API-Key": CI_KEY}).status_code == 200
    assert client.get("/api/v1/agents", headers={"Authorization": f"Bearer {ALICE_KEY}"}).status_code == 200
    assert client.get("/api/v1/auth/whoami", headers={"X-API-Key": ALICE_KEY}).json()["principal"] == "alice"
    # public: probes and auth status
    assert client.get("/health/live").status_code == 200
    assert client.get("/api/v1/auth/status").json()["auth_required"] is True
    schemes = client.get("/openapi.json").json()["components"]["securitySchemes"]
    assert {"APIKeyHeader", "HTTPBearer"} <= set(schemes)


@pytest.mark.db
def test_every_v1_rest_route_is_protected(client, keys):
    public = {"/api/v1/auth/status"}
    for route in app.routes:
        path = getattr(route, "path", "")
        methods = getattr(route, "methods", None) or set()
        if not path.startswith("/api/v1") or path in public or "GET" not in methods:
            continue
        url = path.replace("{run_id}", "00000000-0000-0000-0000-000000000000").replace("{agent_key}", "x") \
                  .replace("{task_key}", "t").replace("{name}", "x")
        assert client.get(url).status_code == 401, path


@pytest.mark.db
def test_requests_without_a_key_never_lock_anyone_out(client, keys, monkeypatch):
    """Regression (found in Docker): a signed-out dashboard polling without a key locked out the address."""
    monkeypatch.setattr(settings, "AUTH_MAX_FAILURES", 3)
    for _ in range(20):
        assert client.get("/api/v1/agents").status_code == 401
    assert client.get("/api/v1/agents", headers={"X-API-Key": CI_KEY}).status_code == 200


@pytest.mark.db
def test_repeated_failures_are_throttled(client, keys, monkeypatch):
    monkeypatch.setattr(settings, "AUTH_MAX_FAILURES", 3)
    for _ in range(3):
        assert client.get("/api/v1/agents", headers={"X-API-Key": "bad-" + "b" * 30}).status_code == 401
    blocked = client.get("/api/v1/agents", headers={"X-API-Key": CI_KEY})  # even the right key, while locked
    assert blocked.status_code == 429 and blocked.headers["Retry-After"] == "60"
    assert blocked.json()["error"]["code"] == "RATE_LIMITED"
    monkeypatch.setattr(settings, "AUTH_LOCKOUT_S", 0.2)
    time.sleep(0.3)
    assert client.get("/api/v1/agents", headers={"X-API-Key": CI_KEY}).status_code == 200


@pytest.mark.db
def test_runs_record_who_created_them(client, keys):
    plan = {"objective": "o", "planner": "manual",
            "tasks": [{"key": "p", "title": "p", "required_capabilities": ["dataset_analysis"]}]}
    run = client.post("/api/v1/runs", json={"plan": plan, "dataset_csv": "a,b\n1,2\n"},
                      headers={"X-API-Key": ALICE_KEY}).json()
    assert run["options"]["created_by"] == "alice"
    events = client.get(f"/api/v1/runs/{run['id']}/events", headers={"X-API-Key": ALICE_KEY}).json()
    assert events[0]["payload"]["created_by"] == "alice"


# ------------------------------------------------------------------ WebSocket
@pytest.mark.db
def test_stream_requires_key_in_handshake_subprotocol(client, keys):
    with client.websocket_connect("/api/v1/events/stream", subprotocols=["eaos.v1"]) as ws:
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
    assert exc.value.code == 4401
    with client.websocket_connect("/api/v1/events/stream", subprotocols=["eaos.v1", "eaos.key." + "z" * 30]) as ws:
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
    assert exc.value.code == 4401
    plan = {"objective": "o", "planner": "manual",
            "tasks": [{"key": "p", "title": "p", "required_capabilities": ["dataset_analysis"]}]}
    run_id = client.post("/api/v1/runs", json={"plan": plan, "dataset_csv": "a\n1\n"},
                         headers={"X-API-Key": CI_KEY}).json()["id"]
    with client.websocket_connect(f"/api/v1/runs/{run_id}/stream",
                                  subprotocols=["eaos.v1", f"eaos.key.{CI_KEY}"]) as ws:
        assert ws.accepted_subprotocol == "eaos.v1"  # the key itself is never echoed back
        msgs = []
        while not msgs or msgs[-1]["type"] != "end":
            msgs.append(ws.receive_json())
    assert msgs[0]["event_type"] == "RUN_CREATED"


def test_config_module_exposes_settings_singleton():
    assert config.settings is settings
