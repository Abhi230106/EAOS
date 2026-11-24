"""End-to-end smoke test of the current (legacy) REST API.

Pins today's observable behaviour so the refactors in Stages 2–5 can't silently
break the running UI. Assertions are about structure, not about the
fabricated values the audit flagged (those are removed in Stage 8).
"""
from fastapi.testclient import TestClient

from app.main import app


def test_health_agents_capabilities_and_orchestrate():
    with TestClient(app) as client:
        health = client.get("/health").json()
        assert health["status"] == "ok"
        assert health["active_agents"] >= 8

        agents = client.get("/agents").json()
        assert {"id", "name", "capabilities"} <= agents[0].keys()

        caps = client.get("/capabilities").json()["capabilities"]
        assert "anomaly_detection" in caps

        csv = "service,latency_ms\nA,10\nA,11\nA,12\nA,10\nA,11\nB,500\n"
        res = client.post("/orchestrate", json={"user_task": "detect anomalies", "dataset_csv": csv})
        assert res.status_code == 200
        body = res.json()
        assert body["workflow"]["status"] == "COMPLETED"
        assert all(t["status"] == "COMPLETED" for t in body["workflow"]["tasks"].values())
        t1 = body["final_context"]["task_outputs"]["T1"]
        assert t1["rows"] == 6  # uses the submitted CSV, not the sample dataset

        wf_id = body["workflow_id"]
        assert client.get(f"/workflows/{wf_id}/trace").status_code == 200
        assert client.get("/workflows/does-not-exist").status_code == 404


def test_orchestrate_rejects_empty_objective():
    with TestClient(app) as client:
        assert client.post("/orchestrate", json={"user_task": "   "}).status_code == 400


def test_cors_only_allows_configured_origins():
    with TestClient(app) as client:
        allowed = client.options(
            "/health",
            headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
        )
        assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"
        blocked = client.options(
            "/health",
            headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"},
        )
        assert "access-control-allow-origin" not in blocked.headers


def test_legacy_routes_are_marked_deprecated_but_health_is_not():
    with TestClient(app) as c:
        legacy = c.get("/agents")
        assert legacy.headers["Deprecation"] == "true" and "/api/v1" in legacy.headers["Link"]
        assert "Deprecation" not in c.get("/health/live").headers
