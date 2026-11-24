"""API-key authentication (D-12, D-28).

Keys come from ``EAOS_API_KEYS``: a comma-separated list of ``label=key`` pairs (or bare keys, labelled
``key-1``, ``key-2``...). Only SHA-256 digests are kept; a presented key is hashed and compared to each digest
with ``hmac.compare_digest``. With no keys configured, authentication is disabled (development); settings
refuse ``ENVIRONMENT=production`` without keys.

Clients send ``Authorization: Bearer <key>`` or ``X-API-Key: <key>``. Browsers cannot set headers on
WebSockets, so stream clients offer the subprotocols ``eaos.v1`` and ``eaos.key.<key>``; the server accepts
``eaos.v1``. The key never appears in a URL (and so never in access logs).

Repeated failures from one client address are throttled: after ``AUTH_MAX_FAILURES`` failures within
``AUTH_LOCKOUT_S`` seconds, further attempts get 429 until the window passes.

Generate a key:  python -m app.core.auth
"""
from __future__ import annotations

import hmac
import secrets
import time
from collections import defaultdict, deque
from dataclasses import dataclass

from fastapi import Request, Security, WebSocket
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import settings
from app.core.errors import EAOSError, ErrorCode
from app.core.keys import digest as _digest, parse_keys

WS_PROTOCOL = "eaos.v1"
WS_KEY_PREFIX = "eaos.key."


@dataclass(frozen=True)
class Principal:
    name: str
    authenticated: bool  # False when authentication is disabled


ANONYMOUS = Principal("anonymous (auth disabled)", False)


class KeyStore:
    def __init__(self) -> None:
        self._raw: str | None = None
        self._keys: dict[str, bytes] = {}
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    def _sync(self) -> None:
        raw = settings.API_KEYS.get_secret_value() if settings.API_KEYS is not None else None
        if raw != self._raw:  # re-read when settings change (tests, reload)
            self._keys, self._raw = parse_keys(raw), raw

    @property
    def enabled(self) -> bool:
        self._sync()
        return bool(self._keys)

    def identify(self, key: str | None) -> str | None:
        """The label of the matching key, or None. Every digest is compared (no early exit on a match)."""
        self._sync()
        if not key:
            return None
        presented = _digest(key)
        found = None
        for label, digest in self._keys.items():
            if hmac.compare_digest(presented, digest):
                found = label
        return found

    # ------------------------------------------------------------------ throttling
    def _window(self, client: str) -> deque[float]:
        q = self._failures[client]
        cutoff = time.monotonic() - settings.AUTH_LOCKOUT_S
        while q and q[0] < cutoff:
            q.popleft()
        return q

    def check_throttle(self, client: str) -> None:
        if len(self._window(client)) >= settings.AUTH_MAX_FAILURES:
            raise EAOSError(ErrorCode.RATE_LIMITED, "too many failed authentication attempts; try again later")

    def record_failure(self, client: str) -> None:
        self._window(client).append(time.monotonic())

    def reset(self) -> None:
        self._failures.clear()


key_store = KeyStore()


def _client(host: str | None) -> str:
    return host or "unknown"


def _authenticate(key: str | None, client: str) -> Principal:
    if not key_store.enabled:
        return ANONYMOUS
    if not key:
        # A missing key is not a guess (e.g. a signed-out dashboard still polling): refuse, don't count it.
        raise EAOSError(ErrorCode.UNAUTHORIZED, "API key required")
    key_store.check_throttle(client)
    label = key_store.identify(key)
    if label is None:
        key_store.record_failure(client)  # only wrong keys count towards the lockout
        raise EAOSError(ErrorCode.UNAUTHORIZED, "missing or invalid API key")
    return Principal(label, True)


_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="EAOS API key")
_bearer = HTTPBearer(auto_error=False, description="EAOS API key as a bearer token")


async def require_principal(request: Request, api_key: str | None = Security(_api_key_header),
                            bearer: HTTPAuthorizationCredentials | None = Security(_bearer)) -> Principal:
    """FastAPI dependency for REST endpoints (X-API-Key or Authorization: Bearer)."""
    key = api_key or (bearer.credentials if bearer else None)
    principal = _authenticate(key, _client(request.client.host if request.client else None))
    request.state.principal = principal
    return principal


def websocket_principal(ws: WebSocket) -> tuple[Principal | None, str | None]:
    """(principal, subprotocol to accept). principal is None when the key is missing or wrong."""
    offered = [p.strip() for p in ws.headers.get("sec-websocket-protocol", "").split(",") if p.strip()]
    accept = WS_PROTOCOL if WS_PROTOCOL in offered else None
    key = next((p[len(WS_KEY_PREFIX):] for p in offered if p.startswith(WS_KEY_PREFIX)), None)
    try:
        return _authenticate(key, _client(ws.client.host if ws.client else None)), accept
    except EAOSError:
        return None, accept


if __name__ == "__main__":  # python -m app.core.auth
    print(secrets.token_urlsafe(32))
