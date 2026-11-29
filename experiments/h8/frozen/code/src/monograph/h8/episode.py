"""One arm per scenario: its world inserted in a fresh transaction on the worker's connection, a session with the
arm's guard, and, when the agent is done, the final state read and the transaction rolled back."""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any

import psycopg

from monograph import wiring
from monograph.core.spec import SchemaSpec
from monograph.core.vocab import Vocabulary
from monograph.h8.arms import GuardFactory, H8Arm, make_arm
from monograph.qms.executor import EpisodeClock, Executor
from monograph.qms.session import Session, WorldEvent
from monograph.qms.state import State
from monograph.qms.world import Reference, insert_world, world_instances
from monograph.validate.postgres_side import PostgresLoader


class EpisodeFactory:
    def __init__(
        self,
        spec: SchemaSpec,
        reference: Reference,
        connect: Callable[[int], psycopg.Connection[Any]],
        arm: str,
        guard: GuardFactory,
        defs: tuple[dict[str, Any], ...],
        feedback: bool = False,
    ) -> None:
        self._spec = spec
        self._maps = reference.by_iri(spec)
        self._connect = connect
        self._arm = arm
        self._guard = guard
        self._defs = defs
        self._feedback = feedback
        self._local = threading.local()
        self._workers = 0
        self._lock = threading.Lock()

    def _conn(self) -> psycopg.Connection[Any]:
        if not hasattr(self._local, "conn"):
            with self._lock:  # each worker thread gets its own schema
                worker, self._workers = self._workers, self._workers + 1
            self._local.conn = self._connect(worker)
        conn: psycopg.Connection[Any] = self._local.conn
        conn.rollback()  # whatever an earlier scenario on this worker left (it may have stopped on an error)
        return conn

    def __call__(self, scenario: Mapping[str, Any]) -> H8Arm:
        conn = self._conn()
        loader = PostgresLoader(conn, self._spec, wiring.mapper(self._spec, Vocabulary()))
        insert_world(loader, world_instances(self._spec, scenario["world"]))
        executor = Executor(self._spec, EpisodeClock(datetime.fromisoformat(str(scenario["start"]))))
        events = [
            WorldEvent(int(e["after_call"]), str(e["actor"]), str(e["tool"]), e["args"]) for e in scenario["events"]
        ]
        session = Session(
            conn,
            self._spec,
            executor,
            loader,
            str(scenario["actor"]),
            self._guard(),
            self._feedback,
            events,
            self._maps,
        )
        session.initial = session.state()
        return make_arm(self._arm, self._defs, session, dict(scenario))


def finish(arm: H8Arm) -> tuple[State, State]:
    """The gold baseline (the seed world plus what world events changed) and the final state; then roll back."""
    session = arm.session
    assert session is not None
    assert session.initial is not None
    final = session.state()
    baseline = session.initial.apply(session.event_changes)
    session.rollback()
    return baseline, final
