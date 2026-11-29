"""H5.1 stage 2: the bi-temporal log, its queries and tools.

The log populated from the gold stream through the one write path (C3-oracle's path), and asked through C3's
tools, must answer every H5 question with its gold. That is the test the invalidation mutations M25 to M27 fail.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from monograph.h5 import data
from monograph.h5.score import source_matches
from monograph.temporal.events import Script
from monograph.temporal.ingest import header, populate_oracle
from monograph.temporal.log import Fact, MemoryStore, Rows, TemporalLog, Told
from monograph.temporal.query import View
from monograph.temporal.tools import LogTools
from monograph.tools.registry import ToolError

ROOT = Path(__file__).resolve().parents[1]


@cache
def _world() -> tuple[dict[str, Script], list[dict[str, Any]]]:
    return {s.id: s for s in data.scripts(ROOT)}, data.questions(ROOT)


@cache
def _oracle(script_id: str) -> TemporalLog:
    scripts, qs = _world()
    s = scripts[script_id]
    length = "probe" if s.split == "probe" else "L1"
    session = data.sessions([s], qs, data.filler(ROOT), length, data.manifest(ROOT))[s.id]
    log = TemporalLog(MemoryStore(), f"oracle/{s.id}")
    populate_oracle(log, s, session)
    return log


def _reader(log: TemporalLog) -> Callable[[], Rows]:
    return lambda: log.rows


def _answer(tools: LogTools, q: dict[str, Any], script: Script) -> Any:
    """What the tools say, in the question's form, asked the way an agent would."""
    entity, attribute = str(q["entity"]), q["attribute"]
    if q["form"] == "decision":
        status = tools.current(entity, "status")["values"]
        ok = bool(status) and status[0]["value"] == "qa_review"
        for etype in ("deviation", "oos"):
            for item in tools.current(entity_type=etype, attribute="batch", value=entity)["entities"]:
                s = tools.current(item, "status")["values"]
                ok = ok and not (s and s[0]["value"] == "open")
        return "yes" if ok else "no"
    if q["form"] == "values":
        return [r["value"] for r in tools.changes_since(entity, attribute, str(q["asked"]))["changes"]]
    if q["form"] == "provenance":
        value = script.event(q["gold"]["event"]).value
        told = tools.provenance(entity, attribute, value)["told"]
        return [(r["told_by"], r["learned_on"]) for r in told]
    if q.get("asked") and (q["type"] == "M2" or q.get("variant") == "as_of"):
        row = tools.as_of(entity, attribute, str(q["asked"]))["value"]
        return row["value"] if row else None
    rows = tools.current(entity, attribute)["values"]
    return rows[0]["value"] if rows else None


def test_the_oracle_log_answers_every_question_with_its_gold() -> None:
    from monograph.temporal.events import canonical

    scripts, qs = _world()
    wrong = []
    for q in qs:
        s = scripts[q["script"]]
        log = _oracle(s.id)
        tools = LogTools(_reader(log), datetime.fromisoformat(q["at"]))
        got = _answer(tools, q, s)
        gold = q["gold"]
        if q["form"] == "decision":
            ok = got == gold["decision"]
        elif q["form"] == "values":
            ok = [canonical(q["entity_type"], q["attribute"], v) for v in got] == gold["values"]
        elif q["form"] == "provenance":
            ok = len(got) == 1 and source_matches(gold["source"], got[0][0]) and got[0][1] == gold["learned_on"]
        else:
            ok = canonical(q["entity_type"], q["attribute"], got) == gold["value"]
        if not ok:
            wrong.append((q["id"], q["type"], got, gold))
    assert not wrong, f"{len(wrong)} of {len(qs)} questions: {wrong[:5]}"


def test_every_retraction_in_the_stream_finds_its_target() -> None:
    scripts, _ = _world()
    for sid in scripts:
        log = _oracle(sid)
        assert not log.dropped, (sid, log.dropped[:3])
        n_retract = sum(e.kind == "retract" for e in scripts[sid].events)
        assert len(log.rows.invalidations) == n_retract


# ------------------------------------------------------------------------------------------- small cases

T0 = datetime(2026, 12, 1, 9, 0)


def _t(n: int) -> Told:
    return Told(n, T0.replace(hour=9 + n), "Tom Becker", "email")


def _f(value: str, day: int, kind: str = "assert") -> Fact:
    return Fact("batch", "B-00001", "status", value, date(2026, 11, day), kind)  # type: ignore[arg-type]


def test_a_late_arrival_splits_an_interval_and_queries_never_see_the_future() -> None:
    log = TemporalLog(MemoryStore(), "t")
    log.write([_f("in_production", 1)], _t(0))
    log.write([_f("released", 20)], _t(1))
    log.write([_f("qa_review", 10)], _t(2))  # learned after the release, valid before it
    before = View(log.rows, _t(2).at)
    after = View(log.rows, _t(3).at)
    assert before.value_on("B-00001", "status", date(2026, 11, 15)).canonical == "in_production"  # type: ignore[union-attr]
    assert after.value_on("B-00001", "status", date(2026, 11, 15)).canonical == "qa_review"  # type: ignore[union-attr]
    assert [a.canonical for a in after.values_after("B-00001", "status", date(2026, 11, 2))] == [
        "qa_review",
        "released",
    ]
    asked_before = LogTools(lambda: log.rows, _t(2).at)  # the late arrival is recorded after this question
    assert asked_before.as_of("B-00001", "status", "2026-11-15")["value"]["value"] == "in_production"


def test_a_correction_of_a_correction_keeps_the_last_and_a_retraction_reopens_the_interval() -> None:
    log = TemporalLog(MemoryStore(), "t")
    log.write([_f("qa_review", 1)], _t(0))
    log.write([_f("on_hold", 5)], _t(1))
    log.write([_f("on_hold", 5, "retract"), _f("quarantined", 5)], _t(2))
    log.write([_f("quarantined", 5, "retract"), _f("on_hold", 5)], _t(3))
    v = View(log.rows, _t(4).at)
    assert v.current("B-00001", "status").canonical == "on_hold"  # type: ignore[union-attr]
    assert v.current("B-00001", "status").id == 6  # type: ignore[union-attr]  # the re-assertion, not the first
    log.write([_f("on_hold", 5, "retract")], _t(4))  # nothing replaces it: qa_review holds again
    v = View(log.rows, _t(5).at)
    assert v.current("B-00001", "status").canonical == "qa_review"  # type: ignore[union-attr]
    assert v.valid_to(log.rows.assertions[0]) is None
    assert len(v.invalidated("B-00001", "status")) == 3


def test_a_retraction_naming_no_valid_assertion_is_dropped() -> None:
    log = TemporalLog(MemoryStore(), "t")
    log.write([_f("qa_review", 1)], _t(0))
    assert log.write([_f("released", 1, "retract")], _t(1)) == []
    assert log.dropped[0][2] == "names no valid assertion"


def test_tools_explain_bad_arguments() -> None:
    log = TemporalLog(MemoryStore(), "t")
    log.write([_f("qa_review", 1)], _t(0))
    tools = LogTools(lambda: log.rows, _t(1).at)
    with pytest.raises(ToolError, match="did you mean"):
        tools.current("B-0000")
    with pytest.raises(ToolError, match="no attribute"):
        tools.history("B-00001", "version")
    assert '"qa_review"' in tools.execute("as_of", {"entity": "B-00001", "attribute": "status", "date": "2026-11-02"})


def test_headers_parse_into_channel_and_sender() -> None:
    from monograph.sessions.generate import Turn

    t = Turn(
        4, T0, "update", "## Turn 4 | Mon 2026-11-30 08:13 | email from Tom Becker (production) to Sam Okafor\nHi", 0
    )
    h = header(t)
    assert (h.channel, h.sender) == ("email", "Tom Becker")
