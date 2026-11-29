"""H5.1 stage 3: C1, C3 and C3-oracle with fake clients, the extraction repair loop, and the cost accounting."""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from monograph import wiring
from monograph.core.instances import Instantiator
from monograph.core.vocab import Vocabulary
from monograph.extract.config import SETTINGS
from monograph.extract.llm import FakeClient, LlmRequest, scripted
from monograph.h5 import data
from monograph.h5_1 import cost
from monograph.memory.c1 import K, N, RollingSummary
from monograph.memory.c3 import RECENT_TURNS, LogMemory
from monograph.sessions.generate import Session, Turn
from monograph.temporal.events import Script, canonical
from monograph.temporal.extract import Extractor, Prompts
from monograph.temporal.log import MemoryStore, TemporalLog
from monograph.temporal.tools import LogTools, reference_answer
from monograph.validate.shacl_side import ShaclValidator

ROOT = Path(__file__).resolve().parents[1]
HAIKU = "claude-haiku-5-5"


@cache
def _probe() -> tuple[Script, Session, list[dict[str, Any]]]:
    s = next(x for x in data.scripts(ROOT) if x.split == "probe")
    qs = [q for q in data.questions(ROOT) if q["script"] == s.id]
    session = data.sessions([s], qs, data.filler(ROOT), "probe", data.manifest(ROOT))[s.id]
    return s, session, qs


@cache
def _extractor_parts() -> tuple[Prompts, Instantiator, ShaclValidator]:
    spec = wiring.build_spec()
    schema = json.loads((wiring.generated_dir(ROOT) / wiring.H5_1_EXTRACTION_SCHEMA_FILE).read_text())
    shacl = ShaclValidator(wiring.shapes_graph(ROOT), wiring.mapper(spec, Vocabulary()))
    return Prompts.build(schema), Instantiator(spec), shacl


def _extractor(client: Any) -> Extractor:
    prompts, inst, shacl = _extractor_parts()
    return Extractor(client, HAIKU, SETTINGS, prompts, inst, shacl)


def _gold_extraction(script: Script, session: Session) -> dict[str, str]:
    """Turn text -> what a perfect extractor returns for it: the stream's events of an update turn, nothing else."""
    events = {e.id: e for e in script.events}
    out = {}
    for t in session.turns:
        assertions = []
        if t.update is not None:
            ut = script.turns[t.update]
            for e in (events[i] for i in ut.events):
                assertions.append(
                    {
                        "kind": e.kind,
                        "entity_type": e.entity_type,
                        "entity": e.entity,
                        "attribute": e.attribute,
                        "value": e.value,
                        "valid_from": e.valid_from,
                        "told_by": ut.source.name,
                    }
                )
        out[t.text] = json.dumps({"assertions": assertions})
    return out


def _turn_of(request: LlmRequest) -> str:
    return request.messages[0].text.removeprefix("Turn:\n\n")


# ------------------------------------------------------------------------------------------- C3


def test_c3_with_a_perfect_extractor_answers_every_question_like_the_oracle() -> None:
    s, session, qs = _probe()
    answers = _gold_extraction(s, session)
    client = FakeClient(lambda r: (answers[_turn_of(r)], "end_turn"))
    log = TemporalLog(MemoryStore(), "c3")
    mem = LogMemory("C3", s, session, qs, log, _extractor(client))
    steps = mem.prepare()
    last = max(datetime.fromisoformat(q["at"]) for q in qs)
    assert len(steps) == sum(t.at < last for t in session.turns)  # every turn before the last question is read
    assert {st["turn_kind"] for st in steps} == {"update", "filler"}
    assert all(not st["dropped"] and st["invalid"] is None for st in steps)
    for q in qs:
        tools = LogTools(lambda: log.rows, datetime.fromisoformat(q["at"]))
        got = reference_answer(tools, q, s)
        gold = q["gold"]
        if q["form"] == "values":
            assert [canonical(q["entity_type"], q["attribute"], v) for v in got] == gold["values"], q["id"]
        elif q["form"] == "value":
            assert canonical(q["entity_type"], q["attribute"], got) == gold["value"], q["id"]
        elif q["form"] == "decision":
            assert got == gold["decision"], q["id"]
    # the prompt carries the log's own context, never the stream
    later = client.requests[-1].system
    assert "Entities in the store" in later
    assert "probe-e" not in later


def test_c3_oracle_needs_no_extractor_and_costs_nothing() -> None:
    s, session, qs = _probe()
    mem = LogMemory("C3-oracle", s, session, qs, TemporalLog(MemoryStore(), "o"), None)
    (step,) = mem.prepare()
    assert step["cost_usd"] == "0"
    assert step["rows"] > 100
    arm, message = mem.for_question(qs[0])
    assert {t["name"] for t in arm.tools} == {
        "current",
        "as_of",
        "history",
        "changes_since",
        "provenance",
        "submit_answer",
    }
    assert message.count("## Turn ") == RECENT_TURNS
    with pytest.raises(ValueError, match="extracts"):
        LogMemory("C3", s, session, qs, TemporalLog(MemoryStore(), "x"), None)


T = Turn(
    5,
    datetime(2026, 12, 3, 10, 0),
    "update",
    "## Turn 5 | Thu 2026-12-03 10:00 | note from Tom Becker\nB-12345 is in QA review since yesterday.",
    0,
)
GOOD = {
    "kind": "assert",
    "entity_type": "batch",
    "entity": "B-12345",
    "attribute": "status",
    "value": "QA review",
    "valid_from": "2026-12-02",
    "told_by": "Tom Becker",
}


def test_the_repair_loops_fix_bad_json_then_an_attribute_the_type_does_not_have() -> None:
    wrong_attribute = {**GOOD, "attribute": "version", "value": "3"}
    client = FakeClient(
        scripted(["not json", json.dumps({"assertions": [wrong_attribute]}), json.dumps({"assertions": [GOOD]})])
    )
    log = TemporalLog(MemoryStore(), "t")
    out = _extractor(client).extract(T, log)
    assert [c.phase for c in out.calls] == ["first", "pydantic", "shacl"]
    assert (out.pydantic_rounds, out.shacl_rounds) == (1, 1)
    assert "has no attribute version" in client.requests[-1].messages[-1].text
    assert log.rows.assertions[0].canonical == "qa_review"  # deterministic repair canonicalized "QA review"
    assert log.rows.assertions[0].source == "Tom Becker"
    assert log.rows.assertions[0].channel == "note"


def test_a_retraction_naming_nothing_gets_candidates_and_is_dropped_if_never_fixed() -> None:
    log = TemporalLog(MemoryStore(), "t")
    _extractor(FakeClient(scripted([json.dumps({"assertions": [GOOD]})]))).extract(T, log)
    bad = {**GOOD, "kind": "retract", "value": "on_hold"}
    later = Turn(
        9, datetime(2026, 12, 4, 9, 0), "update", "## Turn 9 | Fri 2026-12-04 09:00 | note from Tom Becker\nx", 1
    )
    client = FakeClient(scripted([json.dumps({"assertions": [bad]})] * 4))
    out = _extractor(client).extract(later, log)
    assert out.shacl_rounds == 3  # MAX_REPAIR_ROUNDS
    assert "qa_review from 2026-12-02" in client.requests[1].messages[-1].text
    assert out.written == []
    assert out.dropped[0]["why"][0].startswith("the retraction names no statement")


def test_a_fact_valid_after_its_turn_is_refused() -> None:
    future = {**GOOD, "valid_from": "2026-12-09"}
    client = FakeClient(scripted([json.dumps({"assertions": [future]})] * 4))
    out = _extractor(client).extract(T, TemporalLog(MemoryStore(), "t"))
    assert "after the turn's date" in out.dropped[0]["why"][0]


# ------------------------------------------------------------------------------------------- C1


def test_c1_folds_n_turns_whenever_n_plus_k_are_unsummarized() -> None:
    _, session, qs = _probe()
    client = FakeClient(lambda r: (json.dumps({"summary": f"summary {len(r.messages[0].text)}"}), "end_turn"))
    mem = RollingSummary(session, qs, client, HAIKU, SETTINGS)
    steps = mem.prepare()
    last = max(datetime.fromisoformat(q["at"]) for q in qs)
    n_turns = sum(t.at < last for t in session.turns)
    assert len(steps) == (n_turns - K) // N
    assert all(st["ok"] for st in steps)
    for q in qs:
        summary, recent = mem.state(datetime.fromisoformat(q["at"]))
        assert K <= len(recent) < N + K or not summary
    arm, message = mem.for_question(qs[-1])
    assert message.startswith("Summary of the earlier turns:\n\nsummary ")
    assert arm.tools[-1]["name"] == "submit_answer"


# ------------------------------------------------------------------------------------------- cost


def _line(metric: str, **d: Any) -> dict[str, Any]:
    base = {"model": HAIKU, "length": "L2", "split": "dev", "script": "s01"}
    return {"metric": f"h5_1.{metric}", "run_id": "r", "details": {**base, **d}}


def test_cost_per_correct_and_break_even() -> None:
    records = [
        _line("prepare", arm="C3", cost_usd="0.30", turn_kind="filler", calls=1, latency_s=1.0),
        _line("prepare", arm="C3", cost_usd="0.10", turn_kind="update", calls=1, latency_s=1.0),
        *[_line("run", arm="C3", cost_usd="0.002", correct=True, usage={}) for _ in range(10)],
        *[
            _line("run", arm="C0", cost_usd="0.052", correct=i < 9, usage={"cache_read_tokens": 500_000})
            for i in range(10)
        ],
    ]
    per = cost.sessions(records)
    c3 = per[(HAIKU, "C3", "L2", "dev")]["s01"]
    c0 = per[(HAIKU, "C0", "L2", "dev")]["s01"]
    assert c3.ingestion == Decimal("0.40")
    assert c3.ingestion_update_only == Decimal("0.10")
    assert cost.arm_cost({"s01": c3}).per_correct == Decimal("0.042")
    assert cost.break_even(c3, c0) == pytest.approx(8.0)  # 0.40 / (0.052 - 0.002)
    assert cost.break_even(c3, c0, update_only=True) == pytest.approx(2.0)
    assert c0.question_cost_no_cache > c0.question_cost  # 500K tokens at the long-context input rate
    assert cost.break_even(c0, c3) is None


def test_the_run_path_writes_prepare_and_run_lines_under_h5_1() -> None:
    from monograph.agent.llm import FakeToolClient, ToolRequest, tool_use
    from monograph.h5.run import Config, run_config

    s, session, qs = _probe()
    qs = qs[:3]

    def script(request: ToolRequest) -> tuple[list[dict[str, Any]], str]:
        return [tool_use("submit_answer", {"kind": "value", "value": "x"}, "t1")], "tool_use"

    lines: list[tuple[str, Any, dict[str, Any]]] = []
    run_config(
        Config(HAIKU, "C3-oracle", "probe"),
        "probe",
        [s],
        {s.id: session},
        qs,
        lambda sc, se, q: LogMemory("C3-oracle", sc, se, q, TemporalLog(MemoryStore(), "o"), None),
        FakeToolClient(script),
        lambda m, v, d: lines.append((m, v, d)),
        workers=1,
        log=lambda _: None,
        metric="h5_1",
    )
    assert [m for m, _, _ in lines] == ["h5_1.prepare"] + ["h5_1.run"] * 3
    assert lines[1][2]["log"] == "o"


def test_no_cache_cost_prices_cached_tokens_as_input() -> None:
    assert cost.no_cache_cost(HAIKU, {"cache_read_tokens": 1_000_000}) == Decimal("0.50")
    assert cost.no_cache_cost(HAIKU, {"input_tokens": 50_000}) == Decimal("0.005")


def test_c1_asks_again_when_a_summary_is_too_long_and_cuts_it_after_three_rounds() -> None:
    from monograph.memory.c1 import MAX_WORDS

    _, session, qs = _probe()
    long = json.dumps({"summary": "word " * (MAX_WORDS + 50)})
    short = json.dumps({"summary": "fine"})
    first = RollingSummary(session, qs, FakeClient(scripted([long, short] + [short] * 100)), HAIKU, SETTINGS)
    steps = first.prepare()
    assert (steps[0]["calls"], steps[0]["truncated"], steps[0]["summary_words"]) == (2, False, 1)
    cut = RollingSummary(session, qs, FakeClient(lambda r: (long, "end_turn")), HAIKU, SETTINGS)
    steps = cut.prepare()
    assert (steps[0]["calls"], steps[0]["truncated"], steps[0]["summary_words"]) == (4, True, MAX_WORDS)
