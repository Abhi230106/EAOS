"""Live execution events over WebSocket (D-05, D-21).

* ``/api/v1/runs/{run_id}/stream?after_seq=N`` — one run's events with seq > N,
  then live ones; ends with ``{"type": "end", "state": ...}`` once the run is
  finished and every event has been sent.
* ``/api/v1/events/stream?after_seq=N`` — every run's events (for overviews);
  never ends on its own.

Messages: ``{"type": "event", "seq", "run_id", "run_task_id", "agent_id",
"event_type", "message", "payload", "created_at"}``, ``{"type": "heartbeat",
"last_seq"}`` every ``HEARTBEAT_S`` without traffic, and ``{"type": "end"}``.
Events are read from PostgreSQL after commit, so a client that reconnects with
its last ``seq`` misses nothing and never sees rolled-back events.
"""
from __future__ import annotations

import asyncio
import uuid

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.core.auth import websocket_principal
from app.core.logging import get_logger
from app.db.repositories import RunRepository
from app.db.session import get_sessionmaker
from app.runtime.run_manager import TERMINAL_RUN_STATES
from app.telemetry.bus import event_bus

router = APIRouter(tags=["stream"])
logger = get_logger(__name__)

HEARTBEAT_S = 15.0
BATCH = 500
LOOKBACK = 500  # sequence numbers re-checked behind the newest event sent (late commits)
CLOSE_NOT_FOUND = 4404
CLOSE_UNAUTHORIZED = 4401


def _message(e) -> dict:
    return {"type": "event", "seq": e.seq, "run_id": str(e.run_id),
            "run_task_id": str(e.run_task_id) if e.run_task_id else None,
            "agent_id": str(e.agent_id) if e.agent_id else None, "event_type": e.event_type,
            "message": e.message, "payload": e.payload, "created_at": e.created_at.isoformat()}


class EventCursor:
    """Which persisted events a stream has not sent yet.

    Sequence numbers are assigned when an event is *inserted*, but transactions commit in any order: with tasks
    running in parallel, event 100 can commit after event 101. A reader that only asked for "seq > last" would
    then skip 100 for ever (the audit log has it, the live stream would not). So every read looks back
    ``LOOKBACK`` sequence numbers behind the newest event sent and sends whatever it has not sent yet; a late
    event can arrive slightly out of order, never lost. Events at or below the client's ``after_seq`` are never
    sent (the client already has them).
    """

    def __init__(self, run_id: uuid.UUID | None, after_seq: int):
        self.run_id, self.floor, self.last = run_id, after_seq, after_seq
        self._sent: set[int] = set()

    async def fresh(self, repo: RunRepository) -> list:
        out = []
        cursor = max(self.floor, self.last - LOOKBACK)
        while True:
            batch = await repo.events_since(cursor, run_id=self.run_id, limit=BATCH)
            for e in batch:
                if e.seq not in self._sent:
                    out.append(e)
                    self._sent.add(e.seq)
                    self.last = max(self.last, e.seq)
                cursor = e.seq
            if len(batch) < BATCH:
                break
        self._sent = {x for x in self._sent if x > self.last - LOOKBACK}
        return out


async def _pump(ws: WebSocket, run_id: uuid.UUID | None, after_seq: int) -> None:
    cursor = EventCursor(run_id, after_seq)
    with event_bus.subscribe(run_id) as signal:  # subscribe first: no wake-up can slip between read and wait
        while True:
            signal.clear()
            async with get_sessionmaker()() as s:
                repo = RunRepository(s)
                for e in await cursor.fresh(repo):
                    await ws.send_json(_message(e))
                if run_id is not None:
                    run = await repo.get_run(run_id)
                    # The terminal state and RUN_FINISHED commit in one transaction, and nothing is written
                    # after it; but the state may have committed after our event read, so read once more.
                    if run is not None and run.state in TERMINAL_RUN_STATES:
                        for e in await cursor.fresh(repo):
                            await ws.send_json(_message(e))
                        await ws.send_json({"type": "end", "state": run.state.value, "last_seq": cursor.last})
                        return
            try:
                await asyncio.wait_for(signal.wait(), timeout=HEARTBEAT_S)
            except TimeoutError:
                await ws.send_json({"type": "heartbeat", "last_seq": cursor.last})


async def _accept(ws: WebSocket) -> bool:
    """Accept the connection; if the API key (offered as subprotocol 'eaos.key.<key>') is missing or wrong,
    close with 4401 so clients can tell an auth failure from a network one."""
    principal, subprotocol = websocket_principal(ws)
    await ws.accept(subprotocol=subprotocol)
    if principal is None:
        await ws.close(code=CLOSE_UNAUTHORIZED, reason="unauthorized")
        return False
    return True


@router.websocket("/runs/{run_id}/stream")
async def run_stream(ws: WebSocket, run_id: uuid.UUID, after_seq: int = Query(0, ge=0)):
    if not await _accept(ws):
        return
    async with get_sessionmaker()() as s:
        if await RunRepository(s).get_run(run_id) is None:
            await ws.close(code=CLOSE_NOT_FOUND, reason=f"run {run_id} not found")
            return
    try:
        await _pump(ws, run_id, after_seq)
        await ws.close()
    except WebSocketDisconnect:
        pass


@router.websocket("/events/stream")
async def all_events_stream(ws: WebSocket, after_seq: int = Query(0, ge=0)):
    if not await _accept(ws):
        return
    try:
        await _pump(ws, None, after_seq)
    except WebSocketDisconnect:
        pass
