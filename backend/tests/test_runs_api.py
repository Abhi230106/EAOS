"""/api/v1/runs end to end through the app (background execution, real Postgres)."""
import time

import pytest
from fastapi.testclient import TestClient

from app.main import app

pytestmark = pytest.mark.db

V1 = "/api/v1"
CSV = "service,latency_ms,errors\nauth,45,0\nauth,48,\npay,3500,18\npay,120,1\n"


@pytest.fixture
def client(db_engine):
    with TestClient(app) as c:
        yield c


def _plan(*tasks, objective="profile the dataset"):
    return {"objective": objective, "planner": "manual", "tasks": list(tasks)}


def _wait(client, run_id, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        run = client.get(f"{V1}/runs/{run_id}").json()
        if not run["active"] and run["state"] not in ("PENDING", "RUNNING"):
            return run
        time.sleep(0.05)
    raise AssertionError(f"run {run_id} did not finish: {run}")


def test_data_analyst_run_produces_computed_profile(client):
    res = client.post(f"{V1}/runs", json={
        "plan": _plan({"key": "profile", "title": "Profile", "required_capabilities": ["dataset_analysis"]}),
        "dataset_csv": CSV})
    assert res.status_code == 202
    run_id = res.json()["id"]

    run = _wait(client, run_id)
    assert run["state"] == "SUCCEEDED"
    task = run["tasks"][0]
    assert task["state"] == "SUCCEEDED" and task["findings_kind"] == "computed"
    assert task["assigned_agent_key"] in ("agent-data-analyst", "agent-data-analyst-2")  # two instances (D-32)
    out = task["output"]
    assert out["rows"] == 4 and out["missing_values"]["errors"] == 1  # really counted, not assumed 0
    assert out["statistics"]["latency_ms"]["max"] == 3500.0
    assert out["statistics"]["errors"]["count"] == 3

    attempts = client.get(f"{V1}/runs/{run_id}/tasks/profile/attempts").json()
    assert attempts[0]["agent_key"] == task["assigned_agent_key"] and attempts[0]["duration_ms"] > 0
    assert {c["tool"] for c in attempts[0]["metrics"]["tool_calls"]} == {"file_tool", "python_calc"}

    events = client.get(f"{V1}/runs/{run_id}/events").json()
    types = [e["event_type"] for e in events]
    assert types[0] == "RUN_CREATED" and types[-1] == "RUN_FINISHED" and "AGENT_EVENT" in types
    assert [e["seq"] for e in events] == sorted(e["seq"] for e in events)
    after = client.get(f"{V1}/runs/{run_id}/events", params={"after_seq": events[-2]["seq"]}).json()
    assert [e["event_type"] for e in after] == ["RUN_FINISHED"]

    assert client.get(f"{V1}/runs/{run_id}/context").json()["profile"]["rows"] == 4
    sel = client.get(f"{V1}/runs/{run_id}/selections").json()[0]
    assert sel["ranked"][0]["agent_key"] == task["assigned_agent_key"]  # the chosen instance ranks first

    assert client.post(f"{V1}/runs/{run_id}/cancel").status_code == 409
    assert client.get(f"{V1}/runs").json()[0]["id"] == run_id


def test_no_dataset_fails_honestly_instead_of_using_sample_data(client):
    run_id = client.post(f"{V1}/runs", json={"plan": _plan(
        {"key": "profile", "title": "Profile", "required_capabilities": ["dataset_analysis"]})}).json()["id"]
    run = _wait(client, run_id)
    assert run["state"] == "FAILED"
    assert run["tasks"][0]["error"]["code"] == "INVALID_INPUT"


def test_declared_agent_without_implementation_is_rejected_with_reason(client):
    client.post(f"{V1}/agents", json={"agent_id": "ext-charts", "name": "Charts", "capabilities": ["visualization"]})
    run_id = client.post(f"{V1}/runs", json={"plan": _plan(
        {"key": "chart", "title": "Chart it", "required_capabilities": ["visualization"]})}).json()["id"]
    task = _wait(client, run_id)["tasks"][0]
    assert task["error"]["code"] == "NO_ELIGIBLE_AGENT"
    assert task["error"]["rejected"] == [{"agent_key": "ext-charts", "reason": "offline"}]


@pytest.mark.parametrize("body", [
    {"plan": _plan({"key": "a", "title": "A", "required_capabilities": ["x"], "depends_on": ["b"]},
                   {"key": "b", "title": "B", "required_capabilities": ["x"], "depends_on": ["a"]})},
    {"plan": _plan({"key": "a", "title": "A", "required_capabilities": ["x"], "depends_on": ["ghost"]})},
    {"plan": {"objective": "x", "planner": "manual", "tasks": []}},
    {"plan": _plan({"key": "a", "title": "A", "required_capabilities": ["x"]}), "max_parallel": 0},
])
def test_invalid_plans_rejected_with_422(client, body):
    res = client.post(f"{V1}/runs", json=body)
    assert res.status_code == 422
    assert client.get(f"{V1}/runs").json() == []


def test_cycle_error_is_structured(client):
    res = client.post(f"{V1}/runs", json={"plan": _plan(
        {"key": "a", "title": "A", "required_capabilities": ["x"], "depends_on": ["b"]},
        {"key": "b", "title": "B", "required_capabilities": ["x"], "depends_on": ["a"]})})
    assert res.json()["error"]["code"] == "INVALID_PLAN"


def test_unknown_run_is_404(client):
    missing = "00000000-0000-0000-0000-000000000000"
    assert client.get(f"{V1}/runs/{missing}").status_code == 404
    assert client.post(f"{V1}/runs/{missing}/cancel").status_code == 404
    assert client.get(f"{V1}/runs/{missing}/events").status_code == 404
