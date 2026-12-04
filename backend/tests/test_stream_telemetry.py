"""Stage 9: commit-driven event bus, WebSocket streams, OpenTelemetry span tree."""
from __future__ import annotations

import asyncio
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from starlette.websockets import WebSocketDisconnect

from app.agents.base import BaseAgent
from app.api.v1 import stream as stream_mod
from app.contracts.agent import AgentResult
from app.contracts.plan import PlanSpec
from app.db.repositories import RunRepository
from app.llm.gateway import LLMGateway
from app.llm.providers import OllamaProvider
from app.main import app
from app.registry.catalog import AgentCatalog, agent_catalog
from app.runtime.run_manager import RunManager
from app.telemetry import otel
from app.telemetry.bus import event_bus

CSV = "svc,lat\na,10\na,11\nb,12\nb,900\n"


# ------------------------------------------------------------------ bus
async def test_bus_wakes_run_and_global_subscribers_only():
    with event_bus.subscribe("r1") as mine, event_bus.subscribe("r2") as other, event_bus.subscribe(None) as every:
        event_bus.notify({"r1"})
        assert mine.is_set() and every.is_set() and not other.is_set()
    assert event_bus.subscriber_count() == 0


@pytest.mark.db
async def test_bus_fires_on_commit_not_on_rollback(sessionmaker):
    plan = PlanSpec(objective="x", planner="manual", tasks=[{"key": "a", "title": "a", "required_capabilities": ["x"]}])
    async with sessionmaker() as s:
        run = await RunRepository(s).create_run(plan)
        await s.commit()
    with event_bus.subscribe(run.id) as signal:
        async with sessionmaker() as s:
            await RunRepository(s).append_event(run.id, "PROBE")
            await s.rollback()
        assert not signal.is_set()  # a rolled-back event never wakes anyone
        async with sessionmaker() as s:
            await RunRepository(s).append_event(run.id, "PROBE")
            assert not signal.is_set()  # flushed but not committed
            await s.commit()
        assert signal.is_set()


# ------------------------------------------------------------------ websocket
class SlowProbe(BaseAgent):
    def __init__(self):
        super().__init__("test-slow-probe", "Slow probe", "sleeps", ["slow_probe"])


    async def run(self, ctx):
        await asyncio.sleep(ctx.inputs.get("sleep", 0.6))
        return AgentResult.ok({"slept": True})


@pytest.fixture
def client(db_engine, monkeypatch):
    monkeypatch.setattr(stream_mod, "HEARTBEAT_S", 0.5)
    agent_catalog.add(SlowProbe())
    try:
        with TestClient(app) as c:
            yield c
    finally:
        agent_catalog.remove("test-slow-probe")


def _submit(c, *tasks):
    plan = {"objective": "stream test", "planner": "manual", "tasks": list(tasks)}
    return c.post("/api/v1/runs", json={"plan": plan, "dataset_csv": CSV}).json()["id"]


def _read_until_end(ws, limit=500):
    msgs = []
    for _ in range(limit):
        m = ws.receive_json()
        msgs.append(m)
        if m["type"] == "end":
            return msgs
    raise AssertionError("stream did not end")


@pytest.mark.db
def test_stream_delivers_events_live_while_run_is_running(client):
    run_id = _submit(client, {"key": "slow", "title": "slow", "required_capabilities": ["slow_probe"]},
                     {"key": "after", "title": "after", "required_capabilities": ["slow_probe"], "depends_on": ["slow"],
                      "inputs": {"sleep": 0.1}})
    with client.websocket_connect(f"/api/v1/runs/{run_id}/stream") as ws:
        seen = []
        while True:
            m = ws.receive_json()
            seen.append(m)
            if m["type"] == "event" and m["event_type"] == "TASK_STARTED":
                break
        # received while the run is still executing -> pushed live, not replayed afterwards
        assert client.get(f"/api/v1/runs/{run_id}").json()["state"] == "RUNNING"
        rest = _read_until_end(ws)
    msgs = seen + rest
    events = [m for m in msgs if m["type"] == "event"]
    seqs = [e["seq"] for e in events]
    assert seqs == sorted(seqs) and len(seqs) == len(set(seqs))
    assert events[0]["event_type"] == "RUN_CREATED" and events[-1]["event_type"] == "RUN_FINISHED"
    assert msgs[-1] == {"type": "end", "state": "SUCCEEDED", "last_seq": seqs[-1]}
    db_events = client.get(f"/api/v1/runs/{run_id}/events").json()
    assert [e["seq"] for e in db_events] == seqs  # exactly what is persisted, nothing more or less


@pytest.mark.db
def test_reconnect_with_after_seq_resumes_without_gaps(client):
    run_id = _submit(client, {"key": "a", "title": "a", "required_capabilities": ["slow_probe"], "inputs": {"sleep": 0}})
    with client.websocket_connect(f"/api/v1/runs/{run_id}/stream") as ws:
        full = [m["seq"] for m in _read_until_end(ws) if m["type"] == "event"]
    cut = full[2]
    with client.websocket_connect(f"/api/v1/runs/{run_id}/stream?after_seq={cut}") as ws:
        resumed = [m["seq"] for m in _read_until_end(ws) if m["type"] == "event"]
    assert resumed == [s for s in full if s > cut]


@pytest.mark.db
def test_cancelled_run_stream_ends_with_cancelled(client):
    run_id = _submit(client, {"key": "slow", "title": "slow", "required_capabilities": ["slow_probe"], "inputs": {"sleep": 30}})
    with client.websocket_connect(f"/api/v1/runs/{run_id}/stream") as ws:
        while ws.receive_json().get("event_type") != "TASK_STARTED":
            pass
        assert client.post(f"/api/v1/runs/{run_id}/cancel").json()["state"] == "CANCELLED"
        msgs = _read_until_end(ws)
    assert msgs[-1]["state"] == "CANCELLED"
    assert "TASK_CANCELLED" in [m.get("event_type") for m in msgs]


@pytest.mark.db
def test_unknown_run_is_refused(client):
    with client.websocket_connect("/api/v1/runs/00000000-0000-0000-0000-000000000000/stream") as ws:
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
    assert exc.value.code == 4404


@pytest.mark.db
def test_global_stream_sees_events_from_any_run_and_heartbeats(client):
    with client.websocket_connect("/api/v1/events/stream") as ws:
        first = ws.receive_json()
        assert first["type"] == "heartbeat"  # nothing yet: heartbeat after HEARTBEAT_S
        run_id = _submit(client, {"key": "a", "title": "a", "required_capabilities": ["slow_probe"], "inputs": {"sleep": 0}})
        types = []
        deadline = time.time() + 15
        while "RUN_FINISHED" not in types and time.time() < deadline:
            m = ws.receive_json()
            if m["type"] == "event":
                assert m["run_id"] == run_id
                types.append(m["event_type"])
    assert types[0] == "RUN_CREATED" and types[-1] == "RUN_FINISHED"


# ------------------------------------------------------------------ OpenTelemetry
class Thinker(BaseAgent):
    def __init__(self):
        super().__init__("test-thinker", "Thinker", "asks the model", ["think"])


    async def run(self, ctx):
        r = await ctx.generate([{"role": "user", "content": "hi"}], purpose="test")
        return AgentResult.ok({"text": r.text})


@pytest.fixture
def spans():
    exporter = InMemorySpanExporter()
    otel.configure(span_exporter=exporter)
    yield exporter
    otel.configure("none")


@pytest.mark.db
async def test_run_produces_one_connected_trace(sessionmaker, spans):
    reply = httpx.Response(200, json={"model": "m", "message": {"content": "hello"}, "prompt_eval_count": 3, "eval_count": 2})
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: reply))

    async def no_usage(**_):
        return None

    gw = LLMGateway({"ollama": OllamaProvider("http://o", "m", client=http)}, default_provider="ollama",
                    record_usage=no_usage)
    catalog = AgentCatalog()
    catalog.add(Thinker())
    async with sessionmaker() as s:
        await catalog.sync_to_db(s)
        await s.commit()
    mgr = RunManager(catalog, sessionmaker=lambda: sessionmaker, llm=lambda: gw)
    plan = PlanSpec(objective="t", planner="manual", tasks=[
        {"key": "a", "title": "a", "required_capabilities": ["think"]},
        {"key": "b", "title": "b", "required_capabilities": ["think"], "depends_on": ["a"]},
        {"key": "nope", "title": "nope", "required_capabilities": ["unroutable"]}])
    run = await mgr.submit(plan)
    await mgr.wait(run.id, 10)

    finished = spans.get_finished_spans()
    by_name: dict[str, list] = {}
    for sp in finished:
        by_name.setdefault(sp.name, []).append(sp)
    root, = by_name["eaos.run"]
    assert root.parent is None and root.attributes["eaos.run_state"] == "FAILED"
    assert root.attributes["eaos.tasks.succeeded"] == 2 and root.attributes["eaos.tasks.failed"] == 1
    assert {sp.context.trace_id for sp in finished} == {root.context.trace_id}  # one trace

    tasks = {sp.attributes["eaos.task_key"]: sp for sp in by_name["eaos.task"]}
    assert all(sp.parent.span_id == root.context.span_id for sp in tasks.values())
    assert tasks["nope"].attributes["eaos.task_state"] == "FAILED" and not tasks["nope"].status.is_ok
    attempts = by_name["eaos.attempt"]
    assert {a.parent.span_id for a in attempts} == {tasks["a"].context.span_id, tasks["b"].context.span_id}
    llm = by_name["eaos.llm.generate"]
    assert {sp.parent.span_id for sp in llm} == {a.context.span_id for a in attempts}
    assert llm[0].attributes["gen_ai.usage.input_tokens"] == 3 and llm[0].attributes["gen_ai.request.model"] == "m"
    rejected = [sp for sp in by_name["eaos.select"] if sp.attributes["eaos.eligible"] == 0]
    assert len(rejected) == 1

    async with sessionmaker() as s:
        started = [e for e in await RunRepository(s).events_after(run.id) if e.event_type == "RUN_STARTED"][0]
    assert started.payload["trace_id"] == format(root.context.trace_id, "032x")
    await http.aclose()


@pytest.mark.db
async def test_stream_cursor_sends_an_event_that_commits_after_a_newer_one(sessionmaker):
    """Regression (smoke test 12/13 after restarts): seq is assigned at insert, commits can land out of order."""
    from app.api.v1.stream import EventCursor
    from app.contracts.plan import PlanSpec
    from app.db.repositories import RunRepository
    plan = PlanSpec(objective="o", planner="manual", tasks=[{"key": "a", "title": "a", "required_capabilities": ["x"]}])
    async with sessionmaker() as s:
        run = await RunRepository(s).create_run(plan)
        await s.commit()
        run_id = run.id
    cursor = EventCursor(run_id, 0)
    slow, fast = sessionmaker(), sessionmaker()
    try:
        early = await RunRepository(slow).append_event(run_id, "EARLY")  # gets the lower seq, not committed yet
        late = await RunRepository(fast).append_event(run_id, "LATE")
        await fast.commit()
        assert early.seq < late.seq
        async with sessionmaker() as s:
            assert [e.event_type for e in await cursor.fresh(RunRepository(s))] == ["LATE"]
        await slow.commit()
        async with sessionmaker() as s:
            assert [e.event_type for e in await cursor.fresh(RunRepository(s))] == ["EARLY"]  # not lost
            assert await cursor.fresh(RunRepository(s)) == []  # and never sent twice
    finally:
        await slow.close()
        await fast.close()
