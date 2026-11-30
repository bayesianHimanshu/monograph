"""The bi-temporal, append-only assertion log (docs/h5_1/PLAN.md, "The bi-temporal log").

Three kinds of row, never updated or deleted:

* `AssertionRow`: one statement as told, with when it holds (`valid_from`), when we learned it (`recorded_at`), and
  who told us on which channel in which turn. A retraction is an assertion row of kind `retract` naming the fact it
  takes back;
* `InvalidationRow`: an assertion taken back, and the retraction that took it back (`invalidated_by`);
* `ClosureRow`: an assertion's `valid_to` as set at `recorded_at` by a later assertion (`closed_by`), or reopened
  (`valid_to` None) when what closed it was taken back.

`TemporalLog` is the one write path, used by C3 (extracted facts) and C3-oracle (the gold stream's events) alike.
After every write it recomputes the intervals of the attribute it touched and appends a closure row for each
assertion whose `valid_to` changed, so at any knowledge time the latest closure recorded by then is the interval's
end as known then. A retraction names a fact (entity, attribute, value, `valid_from`), not a row: it takes back the
latest recorded assertion of that fact that is still valid, as known when the retraction is recorded.

Two stores share the `LogStore` interface: `MemoryStore` for unit tests and `PostgresStore` for runs (schema
`h5_1`, UPDATE, DELETE and TRUNCATE refused by triggers). Queries are in `temporal/query.py`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal, Protocol

from monograph.temporal.events import canonical

Kind = Literal["assert", "retract"]


@dataclass(frozen=True, slots=True)
class Fact:
    """What a turn states, before it is written: an assertion, or a retraction of the fact it names."""

    entity_type: str
    entity: str
    attribute: str
    value: str
    valid_from: date
    kind: Kind = "assert"
    name: str = ""  # how the turn names the entity (a product, a firm), if it does

    @property
    def canonical(self) -> str | None:
        return canonical(self.entity_type, self.attribute, self.value)


@dataclass(frozen=True, slots=True)
class Told:
    """Where a fact came from: the turn, its time, its sender as the turn header states it, and the channel."""

    turn: int
    at: datetime
    source: str
    channel: str
    round: int = 0  # the extraction round that produced the fact (0: first extraction, or the oracle)


@dataclass(frozen=True, slots=True)
class AssertionRow:
    id: int  # 1, 2, ... in recording order within a log
    kind: Kind
    entity_type: str
    entity: str
    attribute: str
    value: str
    canonical: str
    valid_from: date
    recorded_at: datetime
    source: str
    channel: str
    turn: int
    round: int
    name: str = ""

    def fact(self) -> tuple[str, str, str, date]:
        return (self.entity, self.attribute, self.canonical, self.valid_from)


@dataclass(frozen=True, slots=True)
class InvalidationRow:
    assertion: int
    invalidated_by: int
    recorded_at: datetime


@dataclass(frozen=True, slots=True)
class ClosureRow:
    seq: int
    assertion: int
    valid_to: date | None  # None: open again
    closed_by: int | None
    recorded_at: datetime


@dataclass(frozen=True, slots=True)
class Rows:
    assertions: tuple[AssertionRow, ...] = ()
    invalidations: tuple[InvalidationRow, ...] = ()
    closures: tuple[ClosureRow, ...] = ()


class LogStore(Protocol):
    def append(
        self,
        log: str,
        assertions: Sequence[AssertionRow],
        invalidations: Sequence[InvalidationRow],
        closures: Sequence[ClosureRow],
    ) -> None: ...

    def rows(self, log: str) -> Rows: ...


@dataclass
class MemoryStore:
    """Append-only lists per log."""

    _logs: dict[str, Rows] = field(default_factory=dict)

    def append(
        self,
        log: str,
        assertions: Sequence[AssertionRow],
        invalidations: Sequence[InvalidationRow],
        closures: Sequence[ClosureRow],
    ) -> None:
        r = self._logs.get(log, Rows())
        self._logs[log] = Rows(
            r.assertions + tuple(assertions), r.invalidations + tuple(invalidations), r.closures + tuple(closures)
        )

    def rows(self, log: str) -> Rows:
        return self._logs.get(log, Rows())


class TemporalLog:
    """The write path for one log. It keeps the log's rows in memory (it is the log's only writer) and appends
    every new row to the store."""

    def __init__(self, store: LogStore, log: str) -> None:
        self.store = store
        self.log = log
        self.rows = store.rows(log)
        self.dropped: list[tuple[Fact, Told, str]] = []  # facts not written, and why

    # ------------------------------------------------------------------------------------- writing

    def write(self, facts: Sequence[Fact], told: Told) -> list[AssertionRow]:
        """Write one turn's facts in order; return the rows written (retractions included)."""
        out = []
        for f in facts:
            row = self._retract(f, told) if f.kind == "retract" else self._assert(f, told)
            if row is not None:
                out.append(row)
        return out

    def _row(self, f: Fact, told: Told, value: str) -> AssertionRow:
        return AssertionRow(
            id=len(self.rows.assertions) + 1,
            kind=f.kind,
            entity_type=f.entity_type,
            entity=f.entity,
            attribute=f.attribute,
            value=f.value,
            canonical=value,
            valid_from=f.valid_from,
            recorded_at=told.at,
            source=told.source,
            channel=told.channel,
            turn=told.turn,
            round=told.round,
            name=f.name,
        )

    def _assert(self, f: Fact, told: Told) -> AssertionRow | None:
        value = f.canonical
        if value is None:
            self.dropped.append((f, told, "not a value of the attribute"))
            return None
        row = self._row(f, told, value)
        self._append([row], [])
        self._reclose(f.entity, f.attribute, told.at)
        return row

    def _retract(self, f: Fact, told: Told) -> AssertionRow | None:
        value = f.canonical
        target = self._target(f, value)
        if value is None or target is None:
            self.dropped.append((f, told, "names no valid assertion"))
            return None
        row = self._row(f, told, value)
        self._append([row], [InvalidationRow(target.id, row.id, told.at)])
        self._reclose(f.entity, f.attribute, told.at)
        return row

    def _target(self, f: Fact, value: str | None) -> AssertionRow | None:
        """The latest recorded assertion of the fact a retraction names that is still valid."""
        gone = {i.assertion for i in self.rows.invalidations}
        for a in reversed(self.rows.assertions):
            if a.kind == "assert" and a.id not in gone and a.fact() == (f.entity, f.attribute, value, f.valid_from):
                return a
        return None

    def _reclose(self, entity: str, attribute: str, at: datetime) -> None:
        """Append a closure row for every valid assertion of this attribute whose `valid_to` has changed: at one
        `valid_from` the last recorded wins (the others get an empty interval); each winner ends where the next
        begins; the last is open."""
        gone = {i.assertion for i in self.rows.invalidations}
        valid = sorted(
            (
                a
                for a in self.rows.assertions
                if a.kind == "assert" and a.entity == entity and a.attribute == attribute and a.id not in gone
            ),
            key=lambda a: (a.valid_from, a.id),
        )
        winners: list[AssertionRow] = []
        for a in valid:
            if winners and winners[-1].valid_from == a.valid_from:
                winners[-1] = a
            else:
                winners.append(a)
        want: dict[int, tuple[date | None, int | None]] = {}
        for i, w in enumerate(winners):
            nxt = winners[i + 1] if i + 1 < len(winners) else None
            want[w.id] = (nxt.valid_from, nxt.id) if nxt else (None, None)
        for a in valid:
            if a.id not in want:
                winner = next(w for w in winners if w.valid_from == a.valid_from)
                want[a.id] = (a.valid_from, winner.id)
        now = {c.assertion: (c.valid_to, c.closed_by) for c in self.rows.closures}
        seq = len(self.rows.closures)
        closures = []
        for a in valid:
            if now.get(a.id, (None, None)) != want[a.id]:
                seq += 1
                closures.append(ClosureRow(seq, a.id, want[a.id][0], want[a.id][1], at))
        if closures:
            self._append([], [], closures)

    def _append(
        self,
        assertions: Sequence[AssertionRow],
        invalidations: Sequence[InvalidationRow],
        closures: Sequence[ClosureRow] = (),
    ) -> None:
        self.store.append(self.log, assertions, invalidations, closures)
        r = self.rows
        self.rows = Rows(
            r.assertions + tuple(assertions), r.invalidations + tuple(invalidations), r.closures + tuple(closures)
        )


# ------------------------------------------------------------------------------------------- Postgres

SCHEMA = "h5_1"
DATABASE = "monograph_h5_1"

DDL = """
CREATE SCHEMA IF NOT EXISTS h5_1;
CREATE TABLE IF NOT EXISTS h5_1.assertion (
    log text NOT NULL,
    id integer NOT NULL,
    kind text NOT NULL CHECK (kind IN ('assert', 'retract')),
    entity_type text NOT NULL,
    entity text NOT NULL,
    attribute text NOT NULL,
    value text NOT NULL,
    canonical text NOT NULL,
    valid_from date NOT NULL,
    recorded_at timestamp NOT NULL,
    source text NOT NULL,
    channel text NOT NULL,
    turn integer NOT NULL,
    round integer NOT NULL,
    PRIMARY KEY (log, id)
);
ALTER TABLE h5_1.assertion ADD COLUMN IF NOT EXISTS name text NOT NULL DEFAULT '';
CREATE TABLE IF NOT EXISTS h5_1.invalidation (
    log text NOT NULL,
    assertion integer NOT NULL,
    invalidated_by integer NOT NULL,
    recorded_at timestamp NOT NULL,
    PRIMARY KEY (log, assertion),
    FOREIGN KEY (log, assertion) REFERENCES h5_1.assertion (log, id),
    FOREIGN KEY (log, invalidated_by) REFERENCES h5_1.assertion (log, id)
);
CREATE TABLE IF NOT EXISTS h5_1.closure (
    log text NOT NULL,
    seq integer NOT NULL,
    assertion integer NOT NULL,
    valid_to date,
    closed_by integer,
    recorded_at timestamp NOT NULL,
    PRIMARY KEY (log, seq),
    FOREIGN KEY (log, assertion) REFERENCES h5_1.assertion (log, id),
    FOREIGN KEY (log, closed_by) REFERENCES h5_1.assertion (log, id)
);
CREATE OR REPLACE FUNCTION h5_1.append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'h5_1.% is append-only: % refused', TG_TABLE_NAME, TG_OP;
END $$;
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['assertion', 'invalidation', 'closure'] LOOP
        IF NOT EXISTS (
            SELECT 1 FROM pg_trigger WHERE tgname = t || '_append_only' AND tgrelid = ('h5_1.' || t)::regclass
        ) THEN
            EXECUTE format(
                'CREATE TRIGGER %I BEFORE UPDATE OR DELETE ON h5_1.%I FOR EACH ROW EXECUTE FUNCTION h5_1.append_only()',
                t || '_append_only', t);
            EXECUTE format(
                'CREATE TRIGGER %I BEFORE TRUNCATE ON h5_1.%I FOR EACH STATEMENT EXECUTE FUNCTION h5_1.append_only()',
                t || '_no_truncate', t);
        END IF;
    END LOOP;
END $$;
"""


class PostgresStore:
    """The log in Postgres. `connect` returns a psycopg connection (injected); the schema is created if missing and
    never dropped."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn
        with conn.transaction():
            conn.execute(DDL)

    def append(
        self,
        log: str,
        assertions: Sequence[AssertionRow],
        invalidations: Sequence[InvalidationRow],
        closures: Sequence[ClosureRow],
    ) -> None:
        with self._conn.transaction():
            cur = self._conn.cursor()
            if assertions:
                cur.executemany(
                    "INSERT INTO h5_1.assertion VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    [
                        (
                            log,
                            a.id,
                            a.kind,
                            a.entity_type,
                            a.entity,
                            a.attribute,
                            a.value,
                            a.canonical,
                            a.valid_from,
                            a.recorded_at,
                            a.source,
                            a.channel,
                            a.turn,
                            a.round,
                            a.name,
                        )
                        for a in assertions
                    ],
                )
            if invalidations:
                cur.executemany(
                    "INSERT INTO h5_1.invalidation VALUES (%s, %s, %s, %s)",
                    [(log, i.assertion, i.invalidated_by, i.recorded_at) for i in invalidations],
                )
            if closures:
                cur.executemany(
                    "INSERT INTO h5_1.closure VALUES (%s, %s, %s, %s, %s, %s)",
                    [(log, c.seq, c.assertion, c.valid_to, c.closed_by, c.recorded_at) for c in closures],
                )

    def rows(self, log: str) -> Rows:
        q = self._conn.execute
        assertions = tuple(
            AssertionRow(*r[1:]) for r in q("SELECT * FROM h5_1.assertion WHERE log = %s ORDER BY id", [log]).fetchall()
        )
        invalidations = tuple(
            InvalidationRow(*r[1:])
            for r in q(
                "SELECT * FROM h5_1.invalidation WHERE log = %s ORDER BY invalidated_by, assertion", [log]
            ).fetchall()
        )
        closures = tuple(
            ClosureRow(*r[1:]) for r in q("SELECT * FROM h5_1.closure WHERE log = %s ORDER BY seq", [log]).fetchall()
        )
        return Rows(assertions, invalidations, closures)
