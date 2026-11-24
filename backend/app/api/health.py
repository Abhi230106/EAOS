"""Liveness and readiness probes (used by the dashboard, Docker healthchecks and the smoke test)."""
from fastapi import APIRouter, Response, status

from app.db.session import database_status

router = APIRouter(tags=["health"])


@router.get("/health/live")
async def liveness() -> dict:
    """The process is up. No dependencies are checked."""
    return {"status": "ok"}


@router.get("/health/ready")
async def readiness(response: Response) -> dict:
    """Ready to serve: the database is reachable and its schema revision is known."""
    db = await database_status()
    ready = bool(db["ok"])
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ready" if ready else "not_ready", "checks": {"database": db}}
