"""In-process "new events committed" notifications (D-21).

The database is the source of truth for execution events (ordered by the
global identity column ``seq``). This bus only tells listeners *that* a run has
new committed events; listeners then read them with ``events_after(seq)``.

Why not push the event objects themselves: an event added inside a transaction
that later rolls back must never reach a client, and a client that reconnects
must be able to resume without gaps. Reading from the database after commit
gives both for free.

Wiring: ``RunRepository.append_event`` records the run id in the session's
``info``; a SQLAlchemy ``after_commit`` listener (installed below) calls
``notify`` for those runs. Rollbacks discard the pending ids.
"""
from __future__ import annotations

import asyncio
import uuid
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import event
from sqlalchemy.orm import Session

ALL_RUNS = "*"
PENDING_KEY = "eaos_event_runs"


class EventBus:
    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Event]] = defaultdict(set)

    @contextmanager
    def subscribe(self, run_id: uuid.UUID | None) -> Iterator[asyncio.Event]:
        """An ``asyncio.Event`` set whenever ``run_id`` (or, for None, any run) commits new events."""
        key = str(run_id) if run_id is not None else ALL_RUNS
        signal = asyncio.Event()
        self._subscribers[key].add(signal)
        try:
            yield signal
        finally:
            self._subscribers[key].discard(signal)
            if not self._subscribers[key]:
                self._subscribers.pop(key, None)

    def notify(self, run_ids: set[str]) -> None:
        for key in (*run_ids, ALL_RUNS):
            for signal in self._subscribers.get(key, ()):
                signal.set()

    def subscriber_count(self) -> int:
        return sum(len(s) for s in self._subscribers.values())


event_bus = EventBus()


def mark_pending(session_info: dict, run_id: uuid.UUID) -> None:
    session_info.setdefault(PENDING_KEY, set()).add(str(run_id))


@event.listens_for(Session, "after_commit")
def _after_commit(session: Session) -> None:
    runs = session.info.pop(PENDING_KEY, None)
    if runs:
        event_bus.notify(runs)


@event.listens_for(Session, "after_rollback")
def _after_rollback(session: Session) -> None:
    session.info.pop(PENDING_KEY, None)
