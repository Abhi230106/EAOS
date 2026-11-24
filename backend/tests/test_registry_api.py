"""/api/v1 registry, capability index, discovery and health — against real Postgres."""
import pytest
from fastapi.testclient import TestClient

from app.agents.base import BaseAgent
from app.agents.builtin import builtin_agents
from app.contracts.agent import AgentResult
from app.main import app
from app.registry.catalog import agent_catalog

pytestmark = pytest.mark.db

V1 = "/api/v1"


def _contract(key="ext-forecaster", caps=("forecasting",), **kw):
    return {"agent_id": key, "name": "Forecaster", "capabilities": list(caps), **kw}


@pytest.fixture
def client(db_engine):  # db_engine empties the test DB before startup sync runs
    with TestClient(app) as c:
        yield c


def test_startup_persists_builtins_with_health(client):
    agents = client.get(f"{V1}/agents").json()
    assert len(agents) == len(builtin_agents())
    analyst = next(a for a in agents if a["agent_key"] == "agent-data-analyst")
    assert analyst["executable"] is True
    assert analyst["status"] == "ONLINE"
    assert analyst["permitted_tools"] == ["file_tool", "python_calc"]
    assert analyst["last_heartbeat_at"] is not None

    health = client.get(f"{V1}/agents/agent-data-analyst/health").json()
    assert health["recent_checks"][0]["status"] == "ONLINE"
    assert health["recent_checks"][0]["latency_ms"] is not None


def test_startup_sync_is_idempotent(db_engine):
    with TestClient(app) as c:
        first = {a["agent_key"]: a["created_at"] for a in c.get(f"{V1}/agents").json()}
    with TestClient(app) as c:
        second = {a["agent_key"]: a["created_at"] for a in c.get(f"{V1}/agents").json()}
    assert first == second  # same rows updated, none duplicated


def test_get_unknown_agent_returns_structured_404(client):
    res = client.get(f"{V1}/agents/ghost")
    assert res.status_code == 404
    assert res.json() == {"error": {"code": "NOT_FOUND", "message": "agent 'ghost' is not registered"}}


def test_register_contract_without_implementation_is_not_executable(client):
    res = client.post(f"{V1}/agents", json=_contract(version="0.2.0", max_concurrency=2))
    assert res.status_code == 201
    body = res.json()
    assert body["executable"] is False
    assert body["status"] == "OFFLINE"  # honest: nothing in this process can run it
    assert body["version"] == "0.2.0" and body["max_concurrency"] == 2

    health = client.get(f"{V1}/agents/ext-forecaster/health").json()
    assert health["recent_checks"][0]["detail"]["reason"] == "no implementation loaded in this process"

    assert client.post(f"{V1}/agents", json=_contract()).status_code == 409


@pytest.mark.parametrize("bad", [
    _contract(key="Bad Key"),
    _contract(caps=()),
    _contract(version="1.0"),
    _contract(timeout_s=0),
    {"agent_id": "x"},
])
def test_register_rejects_invalid_contracts(client, bad):
    assert client.post(f"{V1}/agents", json=bad).status_code == 422


def test_update_changes_capability_index(client):
    client.post(f"{V1}/agents", json=_contract())
    res = client.put(f"{V1}/agents/ext-forecaster", json=_contract(caps=("forecasting", "time_series"), version="1.1.0"))
    assert res.status_code == 200 and res.json()["capabilities"] == ["forecasting", "time_series"]

    caps = {c["capability"]: c["agents"] for c in client.get(f"{V1}/capabilities").json()}
    assert caps["time_series"] == ["ext-forecaster"]

    mismatch = client.put(f"{V1}/agents/ext-forecaster", json=_contract(key="other"))
    assert mismatch.status_code == 422


def test_code_defined_agent_cannot_be_edited_or_deleted_via_api(client):
    analyst = client.get(f"{V1}/agents/agent-data-analyst").json()
    altered = {"agent_id": analyst["agent_key"], "name": analyst["name"], "capabilities": ["hacked"]}
    assert client.put(f"{V1}/agents/agent-data-analyst", json=altered).status_code == 409
    assert client.delete(f"{V1}/agents/agent-data-analyst").status_code == 409


def test_delete_registered_agent(client):
    client.post(f"{V1}/agents", json=_contract())
    assert client.delete(f"{V1}/agents/ext-forecaster").status_code == 204
    assert client.get(f"{V1}/agents/ext-forecaster").status_code == 404
    assert client.delete(f"{V1}/agents/ext-forecaster").status_code == 404


def test_discovery_requires_all_capabilities_and_respects_enabled(client):
    both = client.get(f"{V1}/discovery", params={"capabilities": "anomaly_detection,outlier_detection"}).json()
    assert [a["agent_key"] for a in both["candidates"]] == ["agent-anomaly-detector", "agent-anomaly-detector-2"]

    # Stage 8: the anomaly detector no longer claims statistical_analysis (it never did that work)
    stat = client.get(f"{V1}/discovery", params={"capabilities": "outlier_detection"}).json()
    assert {a["agent_key"] for a in stat["candidates"]} == {"agent-anomaly-detector", "agent-anomaly-detector-2"}
    stat = client.get(f"{V1}/discovery", params={"capabilities": "statistical_analysis"}).json()
    assert {a["agent_key"] for a in stat["candidates"]} == {"agent-statistical-analyst", "agent-statistical-analyst-2"}

    # the audit's failure case: an unknown capability must match nobody
    none = client.get(f"{V1}/discovery", params={"capabilities": "quantum_teleportation"}).json()
    assert none["candidates"] == []

    assert client.patch(f"{V1}/agents/agent-statistical-analyst", json={"enabled": False}).json()["enabled"] is False
    stat = client.get(f"{V1}/discovery", params={"capabilities": "statistical_analysis"}).json()
    assert [a["agent_key"] for a in stat["candidates"]] == ["agent-statistical-analyst-2"]  # the other instance
    client.patch(f"{V1}/agents/agent-statistical-analyst-2", json={"enabled": False})
    assert client.get(f"{V1}/discovery", params={"capabilities": "statistical_analysis"}).json()["candidates"] == []

    assert client.get(f"{V1}/discovery", params={"capabilities": " , "}).status_code == 422


def test_health_check_reflects_missing_tool(client):
    class NeedsWeb(BaseAgent):
        async def run(self, ctx):
            return AgentResult.ok({})

    agent_catalog.add(NeedsWeb("test-needs-web", "Needs Web", "d", ["research"], permitted_tools=("web_search",)))
    try:
        client.post(f"{V1}/agents", json={"agent_id": "test-needs-web", "name": "Needs Web",
                                          "capabilities": ["research"], "permitted_tools": ["web_search"]})
        check = client.post(f"{V1}/agents/test-needs-web/health-check").json()
        assert check["status"] == "OFFLINE"
        assert check["detail"] == {"missing_tools": ["web_search"]}
        assert client.get(f"{V1}/agents/test-needs-web").json()["executable"] is True
    finally:
        agent_catalog.remove("test-needs-web")


def test_orphaned_python_agent_marked_offline_on_startup(db_engine):
    class Temp(BaseAgent):
        async def run(self, ctx):
            return AgentResult.ok({})

    agent_catalog.add(Temp("test-temp", "Temp", "d", ["temp_cap"]))
    try:
        with TestClient(app) as c:
            assert c.get(f"{V1}/agents/test-temp").json()["status"] == "ONLINE"
    finally:
        agent_catalog.remove("test-temp")
    with TestClient(app) as c:  # restart without the implementation
        row = c.get(f"{V1}/agents/test-temp").json()
    assert row["status"] == "OFFLINE" and row["executable"] is False


