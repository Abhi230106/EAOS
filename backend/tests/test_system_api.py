"""Stage 10 backend support: overview aggregates, effective settings, samples, agent attempts."""
import time

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.agents.builtin import builtin_agents
from app.main import app

pytestmark = pytest.mark.db
V1 = "/api/v1"


@pytest.fixture
def client(db_engine):
    with TestClient(app) as c:
        yield c


def _run_profile(c):
    csv = c.get(f"{V1}/samples/server_metrics.csv").json()["csv"]
    plan = {"objective": "profile", "planner": "manual",
            "tasks": [{"key": "p", "title": "p", "required_capabilities": ["dataset_analysis"]}]}
    run_id = c.post(f"{V1}/runs", json={"plan": plan, "dataset_csv": csv, "selection_strategy": "greedy"}).json()["id"]
    for _ in range(200):
        if not c.get(f"{V1}/runs/{run_id}").json()["active"]:
            return run_id
        time.sleep(0.05)
    raise AssertionError("run did not finish")


def test_overview_is_computed_from_the_database(client):
    empty = client.get(f"{V1}/overview").json()
    assert empty["runs"]["total"] == 0 and empty["attempts"]["success_rate"] is None  # no data -> no number
    n = len(builtin_agents())
    assert empty["agents"]["total"] == n and empty["agents"]["runnable"] <= n

    _run_profile(client)
    o = client.get(f"{V1}/overview").json()
    assert o["runs"]["by_state"] == {"SUCCEEDED": 1} and o["runs"]["last_24h"] == 1
    assert o["attempts"]["success_rate"] == 1.0 and o["attempts"]["duration_ms_p50"] > 0
    assert o["runs"]["duration_s_p50"] > 0 and o["events"]["last_seq"] > 0
    assert o["llm"]["calls"] == 0 and "success_rate" in o["definitions"]


def test_settings_expose_no_secrets(client, monkeypatch):
    from pydantic import SecretStr
    monkeypatch.setattr(settings, "LLM_CLOUD_API_KEY", SecretStr("sk-very-secret"))
    body = client.get(f"{V1}/settings").json()
    assert "sk-very-secret" not in str(body)
    assert body["llm"]["cloud"]["configured"] is True
    assert body["selection"]["weights"]["capability"] == settings.WEIGHT_CAPABILITY
    assert body["database"]["reachable"] is True


def test_samples_are_listed_and_served_without_path_traversal(client):
    names = {s["name"]: s for s in client.get(f"{V1}/samples").json()}
    assert set(names) == {"incident_telemetry.csv", "payments_transactions.csv", "server_metrics.csv"}
    assert names["incident_telemetry.csv"]["rows"] == 60 and names["incident_telemetry.csv"]["synthetic"] is True
    assert client.get(f"{V1}/samples/incident_telemetry.csv").json()["csv"].startswith("timestamp,")
    assert client.get(f"{V1}/samples/..%2F..%2Fbackend%2F.env").status_code == 404
    assert client.get(f"{V1}/samples/README.md").status_code == 404


def test_agent_attempts_list_recent_work(client):
    run_id = _run_profile(client)
    rows = client.get(f"{V1}/agents/agent-data-analyst/attempts").json()
    assert rows[0] == {**rows[0], "run_id": run_id, "task_key": "p", "state": "SUCCEEDED", "attempt_no": 1}
    assert client.get(f"{V1}/agents/ghost/attempts").status_code == 404
