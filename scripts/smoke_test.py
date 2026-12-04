"""End-to-end smoke test of a running EAOS stack (standard library only).

    docker compose up -d --build
    python scripts/smoke_test.py                 # default http://localhost:8080 (through the web container)
    python scripts/smoke_test.py --base http://localhost:8080 --timeout 180 --api-key <key>

The API key comes from --api-key, else $EAOS_API_KEY, else the first key in EAOS_API_KEYS of ./.env.

Checks, in order: the dashboard is served (including a client-side route), the API is ready behind the
proxy, anonymous API calls are refused (401), the agent registry is populated, a run of the release-readiness sample executes and reaches the
planted NO-GO decision, its events stream live over a WebSocket through the proxy, and the persisted
events match what was streamed. Exits 0 only if every check passes.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

RESULTS: list[tuple[str, bool, str]] = []
API_KEY: str | None = None


def load_key(arg: str | None) -> str | None:
    if arg:
        return arg
    if os.environ.get("EAOS_API_KEY"):
        return os.environ["EAOS_API_KEY"]
    env = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
    if os.path.exists(env):
        for line in open(env, encoding="utf-8"):
            if line.strip().startswith("EAOS_API_KEYS="):
                first = line.split("=", 1)[1].strip().split(",")[0]
                return first.split("=", 1)[1] if "=" in first else first
    return None


def check(name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append((name, ok, detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" - {detail}" if detail else ""))
    return ok


def http(base: str, method: str, path: str, body: object | None = None, timeout: float = 30, auth: bool = True):
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if auth and API_KEY:
        headers["Authorization"] = f"Bearer {API_KEY}"
    req = urllib.request.Request(base + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        ctype = r.headers.get("Content-Type", "")
        return r.status, (json.loads(raw) if "json" in ctype and raw else raw.decode("utf-8", "replace"))


def wait_ready(base: str, timeout: float) -> bool:
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        try:
            status, body = http(base, "GET", "/health/ready", timeout=5)
            if status == 200:
                return check("API ready behind the proxy", True, f"database revision {body['checks']['database']['revision']}")
        except (urllib.error.URLError, ConnectionError, TimeoutError, json.JSONDecodeError) as exc:
            last = str(exc)
        time.sleep(2)
    return check("API ready behind the proxy", False, f"not ready after {timeout:.0f}s ({last})")


def ws_collect(base: str, path: str, timeout: float) -> tuple[list[dict], dict | None]:
    """Minimal RFC 6455 client: handshake, then read text frames until {"type": "end"}."""
    u = urlparse(base)
    sock = socket.create_connection((u.hostname, u.port or 80), timeout=timeout)
    key = base64.b64encode(os.urandom(16)).decode()
    protocols = "eaos.v1" + (f", eaos.key.{API_KEY}" if API_KEY else "")  # key in the handshake, not the URL
    sock.sendall((f"GET {path} HTTP/1.1\r\nHost: {u.hostname}:{u.port or 80}\r\nUpgrade: websocket\r\n"
                  f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
                  f"Sec-WebSocket-Protocol: {protocols}\r\n\r\n").encode())
    head = b""
    while b"\r\n\r\n" not in head:
        chunk = sock.recv(1024)
        if not chunk:
            raise ConnectionError("connection closed during handshake")
        head += chunk
    status_line = head.split(b"\r\n", 1)[0].decode()
    if " 101 " not in status_line:
        raise ConnectionError(f"handshake failed: {status_line}")
    buf = head.split(b"\r\n\r\n", 1)[1]

    def need(n: int) -> bytes:
        nonlocal buf
        while len(buf) < n:
            chunk = sock.recv(65536)
            if not chunk:
                raise ConnectionError("stream closed")
            buf += chunk
        out, buf = buf[:n], buf[n:]
        return out

    events, end = [], None
    deadline = time.time() + timeout
    while time.time() < deadline:
        b1, b2 = need(2)
        opcode, length = b1 & 0x0F, b2 & 0x7F
        if length == 126:
            length = int.from_bytes(need(2), "big")
        elif length == 127:
            length = int.from_bytes(need(8), "big")
        payload = need(length)
        if opcode == 0x8:  # close
            break
        if opcode != 0x1:
            continue
        msg = json.loads(payload)
        if msg["type"] == "event":
            events.append(msg)
        elif msg["type"] == "end":
            end = msg
            break
    sock.close()
    return events, end


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", default="http://localhost:8080", help="dashboard URL (nginx, proxies the API)")
    ap.add_argument("--timeout", type=float, default=180, help="seconds to wait for readiness and the run")
    ap.add_argument("--api-key", help="API key (default: $EAOS_API_KEY or the first key in ./.env)")
    args = ap.parse_args()
    global API_KEY
    API_KEY = load_key(args.api_key)
    base = args.base.rstrip("/")
    print(f"EAOS smoke test against {base}")

    try:
        status, html = http(base, "GET", "/")
        check("dashboard served", status == 200 and "<div id=\"root\">" in html)
        status, html = http(base, "GET", "/runs/some-client-route")
        check("client-side routes fall back to the app", status == 200 and "<div id=\"root\">" in html)
    except urllib.error.URLError as exc:
        check("dashboard served", False, str(exc))
        return summary()
    if not wait_ready(base, args.timeout):
        return summary()

    _, auth = http(base, "GET", "/api/v1/auth/status", auth=False)
    if auth["auth_required"]:
        try:
            http(base, "GET", "/api/v1/agents", auth=False)
            check("anonymous API calls refused", False, "got 200 without a key")
        except urllib.error.HTTPError as exc:
            check("anonymous API calls refused", exc.code == 401, f"HTTP {exc.code}")
        if not check("API key available", API_KEY is not None, "" if API_KEY else "no key: pass --api-key"):
            return summary()
        _, me = http(base, "GET", "/api/v1/auth/whoami")
        check("API key accepted", me["authenticated"], f"signed in as {me['principal']}")
    else:
        check("authentication", True, "disabled on this server (development mode)")
    _, agents = http(base, "GET", "/api/v1/agents")
    check("agent registry populated", len(agents) >= 24, f"{len(agents)} agents")
    _, bundles = http(base, "GET", "/api/v1/sample-bundles")
    names = {b["name"] for b in bundles}
    if not check("sample bundles available", "release_readiness" in names, f"{len(names)} bundles"):
        return summary()

    _, bundle = http(base, "GET", "/api/v1/sample-bundles/release_readiness")
    status, run = http(base, "POST", "/api/v1/runs", {"objective": bundle["objective"], "planner": "rule",
                                                      "artifacts": bundle["artifacts"]}, timeout=120)
    check("run accepted", status == 202, f"run {run['id'][:8]}, {len(run['tasks'])} tasks")
    started = time.time()
    try:
        events, end = ws_collect(base, f"/api/v1/runs/{run['id']}/stream?after_seq=0", args.timeout)
        check("events streamed over WebSocket through the proxy", end is not None and len(events) > 0,
              f"{len(events)} events, end state {end and end['state']}")
    except (OSError, ConnectionError, ValueError) as exc:
        check("events streamed over WebSocket through the proxy", False, str(exc))
        events, end = [], None

    while time.time() - started < args.timeout:
        _, run = http(base, "GET", f"/api/v1/runs/{run['id']}")
        if not run["active"] and run["state"] not in ("PENDING", "RUNNING"):
            break
        time.sleep(1)
    check("run finished", run["state"] == "SUCCEEDED", f"{run['state']} in {time.time() - started:.1f}s")
    gate = next((t for t in run["tasks"] if t["task_key"] == "release_gate"), None)
    decision = (gate or {}).get("output", {}) or {}
    decision = decision.get("findings", {}).get("decision")
    check("release gate reaches the planted decision", decision == "NO-GO", f"decision {decision}")
    _, persisted = http(base, "GET", f"/api/v1/runs/{run['id']}/events")
    check("streamed events equal the persisted audit log",
          bool(events) and sorted(e["seq"] for e in events) == [e["seq"] for e in persisted],
          f"{len(events)} streamed / {len(persisted)} stored")
    return summary()


def summary() -> int:
    failed = [n for n, ok, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed" + (f"; failed: {failed}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
