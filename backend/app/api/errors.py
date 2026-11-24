"""Map domain and infrastructure errors to consistent JSON responses.

Body shape: ``{"error": {"code": "...", "message": "..."}}``.
"""
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import InterfaceError, OperationalError

from app.core.errors import EAOSError, ErrorCode
from app.core.logging import get_logger

logger = get_logger(__name__)

_STATUS = {
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.CONFLICT: 409,
    ErrorCode.INVALID_INPUT: 422,
    ErrorCode.INVALID_PLAN: 422,
    ErrorCode.INVALID_STATE_TRANSITION: 409,
    ErrorCode.NO_ELIGIBLE_AGENT: 422,
    ErrorCode.DATABASE_UNAVAILABLE: 503,
    ErrorCode.PROVIDER_UNAVAILABLE: 503,
    ErrorCode.OUTPUT_VALIDATION_FAILED: 502,  # an upstream model returned unusable output
    ErrorCode.TIMEOUT: 504,
    ErrorCode.UNAUTHORIZED: 401,
    ErrorCode.RATE_LIMITED: 429,
}


def _body(code: ErrorCode, message: str) -> dict:
    return {"error": {"code": code.value, "message": message}}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(EAOSError)
    async def _eaos_error(_: Request, exc: EAOSError) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if exc.code == ErrorCode.UNAUTHORIZED else None
        if exc.code == ErrorCode.RATE_LIMITED:
            headers = {"Retry-After": "60"}
        return JSONResponse(status_code=_STATUS.get(exc.code, 500), content=_body(exc.code, exc.message),
                            headers=headers)

    async def _connectivity(request: Request, exc: Exception) -> JSONResponse:
        logger.warning("database unavailable", extra={"path": request.url.path, "error": type(exc).__name__})
        return JSONResponse(status_code=503, content=_body(ErrorCode.DATABASE_UNAVAILABLE,
                                                            "database is unavailable; try again later"))

    # Connection-level failures only (asyncpg raises ConnectionRefusedError etc. before SQLAlchemy wraps them).
    for exc_type in (OperationalError, InterfaceError, ConnectionError):
        app.add_exception_handler(exc_type, _connectivity)
