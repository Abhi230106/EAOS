"""App-level smoke checks: health probes, CORS policy, and that the legacy API is gone."""
from fastapi.testclient import TestClient

from app.main import app


def test_health_probes():
    with TestClient(app) as client:
        assert client.get("/health/live").json() == {"status": "ok"}
        assert client.get("/health/ready").status_code in (200, 503)  # 503 only if the database is down


def test_legacy_unversioned_api_is_removed():
    with TestClient(app) as client:
        for path in ("/agents", "/capabilities", "/health"):
            assert client.get(path).status_code == 404
        assert client.post("/orchestrate", json={"user_task": "x"}).status_code == 404


def test_cors_only_allows_configured_origins():
    with TestClient(app) as client:
        allowed = client.options(
            "/health/live",
            headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
        )
        assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"
        blocked = client.options(
            "/health/live",
            headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"},
        )
        assert "access-control-allow-origin" not in blocked.headers
