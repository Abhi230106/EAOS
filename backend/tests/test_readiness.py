"""Readiness endpoint reflects real database state."""
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app


@pytest.mark.db
def test_ready_when_database_migrated(test_db_url):
    assert settings.DATABASE_URL == test_db_url  # conftest points the app at the test DB
    with TestClient(app) as client:
        res = client.get("/health/ready")
    assert res.status_code == 200
    db = res.json()["checks"]["database"]
    assert db["reachable"] and db["revision"]


def test_not_ready_when_database_unreachable(monkeypatch):
    monkeypatch.setattr(settings, "DATABASE_URL", "postgresql+asyncpg://eaos:x@127.0.0.1:1/none")
    with TestClient(app) as client:
        res = client.get("/health/ready")
        assert client.get("/health/live").status_code == 200  # liveness is independent of the DB
    assert res.status_code == 503
    assert res.json()["checks"]["database"]["reachable"] is False
