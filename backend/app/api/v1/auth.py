"""/api/v1/auth: whether a key is required (public) and who the caller is (protected)."""
from fastapi import APIRouter, Depends

from app.core.auth import Principal, key_store, require_principal

router = APIRouter(tags=["auth"])


@router.get("/auth/status")
async def auth_status() -> dict:
    """Public: lets the dashboard decide whether to show the sign-in screen."""
    return {"auth_required": key_store.enabled, "methods": ["Authorization: Bearer <key>", "X-API-Key: <key>"]}


@router.get("/auth/whoami")
async def whoami(principal: Principal = Depends(require_principal)) -> dict:
    return {"principal": principal.name, "authenticated": principal.authenticated}
