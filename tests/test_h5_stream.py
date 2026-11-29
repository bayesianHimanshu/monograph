"""H5 stage 1: the fetch parsers, the event stream, the questions and their gold."""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest

from monograph.temporal import fetch
from monograph.temporal.events import Script
from monograph.temporal.gold import Knowledge
from monograph.temporal.questions import TYPES, ask_time, naive
from monograph.temporal.stream import build_scripts, load_scripts, scripts_json

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures" / "h5"
PER_TYPE = {"probe": 4, "dev": 5, "test": 5}


def _read(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def world() -> dict[str, Any]:
    out: dict[str, Any] = _read("world.json")
    return out


@pytest.fixture(scope="module")
def scripts() -> list[Script]:
    return load_scripts(_read("stream.json"))


@pytest.fixture(scope="module")
def questions() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = _read("questions.json")["questions"]
    return out


# ------------------------------------------------------------------------------------------- fetch

SPL = b"""<document xmlns="urn:hl7-org:v3"><component><structuredBody>
<component><section><code code="34066-1"/><text><paragraph>WARNING</paragraph></text></section></component>
<component><section><code code="34070-3"/><text><list><item>Hypersensitivity</item><item>Pregnancy</item>
<item>None.</item></list></text></section></component>
</structuredBody></component></document>"""


def test_version_facts_read_the_boxed_warning_and_count_contraindications() -> None:
    facts = fetch.version_facts(SPL, fetch.HistoryEntry(3, date(2020, 1, 2)))
    assert facts.boxed_warning is True
    assert facts.contraindications == 2  # "None." is not a contraindication
    assert fetch.parse_published("Sep 26, 2012") == date(2012, 9, 26)


def test_recalls_have_ordered_real_dates() -> None:
    records = [
        {
            "recall_number": "D-0001-2020",
            "recall_initiation_date": "20200101",
            "center_classification_date": "20200201",
            "termination_date": "20210101",
            "status": "Terminated",
            "classification": "Class II",
        },
        {
            "recall_number": "D-0002-2020",
            "recall_initiation_date": "20200301",
            "center_classification_date": "20200201",
            "status": "Ongoing",
            "classification": "Class I",
        },  # classified before initiation: dropped
    ]
    picked = fetch.select_recalls(records)
    assert [r["recall_number"] for r in picked] == ["D-0001-2020"]
    assert picked[0]["classification"] == "II"


# ------------------------------------------------------------------------------------------- stream


def test_the_committed_stream_and_questions_are_what_the_build_writes(world: dict[str, Any]) -> None:
    built = build_scripts(world)
    assert json.loads(json.dumps(scripts_json(built))) == _read("stream.json")
    from monograph.temporal.questions import generate

    qs = [q for s in built for q in generate(s, PER_TYPE[s.split])]
    assert json.loads(json.dumps(qs)) == _read("questions.json")["questions"]


def test_every_script_has_the_four_kinds_of_correction(scripts: list[Script]) -> None:
    for s in scripts:
        notes = [e.note for e in s.events]
        assert notes.count("retraction") >= 2, s.id
        assert "late" in notes
        assert notes.count("correction") >= 2
        assert any(e.entity_type == "oos" and e.kind == "retract" for e in s.events)


def test_no_fact_is_valid_after_the_turn_that_tells_it(scripts: list[Script]) -> None:
    for s in scripts:
        for e in s.events:
            assert e.valid_date <= s.recorded_at(e).date()
        times = [t.time for t in s.turns]
        assert times == sorted(times)
        assert len(set(times)) == len(times)


def test_retractions_name_an_earlier_assertion_of_the_same_value(scripts: list[Script]) -> None:
    for s in scripts:
        for e in s.events:
            if e.kind == "retract":
                assert e.retracts is not None
                target = s.event(e.retracts)
                assert (target.entity, target.attribute, target.value) == (e.entity, e.attribute, e.value)
                assert target.turn < e.turn


# ------------------------------------------------------------------------------------------- questions


def test_split_sizes(questions: list[dict[str, Any]]) -> None:
    for split, n in (("probe", 4), ("dev", 15), ("test", 45)):
        for t in TYPES:
            assert sum(1 for q in questions if q["split"] == split and q["type"] == t) == n, (split, t)


def test_gold_invariants(scripts: list[Script], questions: list[dict[str, Any]]) -> None:
    by_id = {s.id: s for s in scripts}
    for q in questions:
        s = by_id[q["script"]]
        at = datetime.fromisoformat(str(q["at"]))
        assert at <= ask_time(s, int(str(q["after"])))
        k = Knowledge(s, at)
        if q["type"] in ("M1", "M5"):
            assert q["stale"], q["id"]  # a stale answer exists
        if q["type"] == "M2" and q["attribute"]:
            asked = date.fromisoformat(str(q["asked"]))
            changes = {e.valid_date for e in k.timeline(str(q["entity"]), str(q["attribute"]))}
            assert asked not in changes, q["id"]
        if q["type"] == "M4":
            gold = q["gold"]
            assert isinstance(gold, dict)
            assert q["naive"] != gold.get("value", gold.get("decision")), q["id"]  # None: naive knowledge has no value
        if q["type"] == "M3":
            assert q["gold"]["values"], q["id"]


def test_naive_knowledge_drops_only_corrections(scripts: list[Script]) -> None:
    s = scripts[0]
    n = naive(s)
    dropped = {e.note for e in s.events} - {e.note for e in n.events}
    assert dropped == {"late", "retraction", "correction"}
