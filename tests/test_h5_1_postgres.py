"""H5.1: the Postgres log gives the same rows, and so the same answers, as the memory log; and it is append-only.

Run with `make it` or `pytest -m integration` with MONOGRAPH_PG_DSN set.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime
from pathlib import Path

import pytest

from monograph.h5 import data
from monograph.temporal.ingest import populate_oracle
from monograph.temporal.log import DATABASE, MemoryStore, PostgresStore, TemporalLog

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def conn():  # type: ignore[no-untyped-def]
    import psycopg

    from monograph.ablation.load import with_database

    admin = os.environ.get("MONOGRAPH_PG_DSN", "postgresql://monograph:monograph@localhost:55432/monograph")
    with psycopg.connect(admin, autocommit=True) as c:
        if not c.execute("SELECT 1 FROM pg_database WHERE datname = %s", [DATABASE]).fetchone():
            c.execute(f'CREATE DATABASE "{DATABASE}"')
    with psycopg.connect(with_database(admin, DATABASE), autocommit=True) as c:
        yield c


def test_postgres_and_memory_logs_hold_the_same_rows(conn) -> None:  # type: ignore[no-untyped-def]
    s = next(x for x in data.scripts(ROOT) if x.id == "s01")
    qs = data.questions(ROOT)
    session = data.sessions([s], qs, data.filler(ROOT), "L1", data.manifest(ROOT))[s.id]
    name = f"test/{uuid.uuid4().hex}"
    pg = TemporalLog(PostgresStore(conn), name)
    mem = TemporalLog(MemoryStore(), name)
    populate_oracle(pg, s, session)
    populate_oracle(mem, s, session)
    assert PostgresStore(conn).rows(name) == mem.rows
    assert mem.rows.closures
    assert mem.rows.invalidations


def test_the_postgres_log_refuses_update_delete_and_truncate(conn) -> None:  # type: ignore[no-untyped-def]
    import psycopg

    from monograph.temporal.log import Fact, Told

    name = f"test/{uuid.uuid4().hex}"
    log = TemporalLog(PostgresStore(conn), name)
    log.write(
        [Fact("batch", "B-00001", "status", "qa_review", datetime(2026, 1, 1).date())],
        Told(1, datetime(2026, 1, 1, 9), "x", "note"),
    )
    for stmt in (
        "UPDATE h5_1.assertion SET value = 'released' WHERE log = %s",
        "DELETE FROM h5_1.assertion WHERE log = %s",
    ):
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            conn.execute(stmt, [name])
    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        conn.execute("TRUNCATE h5_1.closure CASCADE")
