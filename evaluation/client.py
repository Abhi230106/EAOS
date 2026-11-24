"""Minimal HTTP client for the EAOS API (standard library only, like scripts/smoke_test.py)."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_key(arg: str | None = None) -> str | None:
    """--api-key, else $EAOS_API_KEY, else the first key of EAOS_API_KEYS in ./.env (never printed)."""
    if arg:
        return arg
    if os.environ.get("EAOS_API_KEY"):
        return os.environ["EAOS_API_KEY"]
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("EAOS_API_KEYS="):
                first = line.split("=", 1)[1].strip().split(",")[0]
                return first.split("=", 1)[1] if "=" in first else first
    return None


class ApiError(Exception):
    def __init__(self, status: int, body: object):
        super().__init__(f"HTTP {status}: {body}")
        self.status, self.body = status, body


class Client:
    def __init__(self, base: str, key: str | None):
        self.base, self.key = base.rstrip("/"), key

    def call(self, method: str, path: str, body: object | None = None, timeout: float = 300) -> object:
        headers = {"Content-Type": "application/json"} if body is not None else {}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        req = urllib.request.Request(self.base + path, method=method, headers=headers,
                                     data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(req, timeout=timeout) as res:
                return json.loads(res.read() or b"null")
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                payload = json.loads(raw)
            except ValueError:
                payload = raw.decode(errors="replace")
            raise ApiError(exc.code, payload) from None

    def get(self, path: str) -> object:
        return self.call("GET", path)

    def post(self, path: str, body: object, timeout: float = 300) -> object:
        return self.call("POST", path, body, timeout)

    def wait_run(self, run_id: str, timeout: float = 600, poll: float = 0.5) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            run = self.get(f"/api/v1/runs/{run_id}")
            if not run["active"] and run["state"] not in ("PENDING", "RUNNING"):
                return run
            if time.monotonic() > deadline:
                raise TimeoutError(f"run {run_id} still {run['state']} after {timeout}s")
            time.sleep(poll)

    def llm_totals(self) -> dict[str, float]:
        """Cumulative LLM usage over all providers (calls, failed, tokens), for before/after differences."""
        tot = {"calls": 0, "failed": 0, "tokens_in": 0, "tokens_out": 0}
        for row in self.get("/api/v1/llm/usage?limit=1")["totals"]:
            for k in tot:
                tot[k] += row.get(k) or 0
        return tot

    def capability_map(self) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
        """(capability -> agents, agent -> capabilities) from the live registry."""
        cap_agents = {c["capability"]: set(c["agents"]) for c in self.get("/api/v1/capabilities")}
        agent_caps: dict[str, set[str]] = {}
        for cap, agents in cap_agents.items():
            for a in agents:
                agent_caps.setdefault(a, set()).add(cap)
        return cap_agents, agent_caps
