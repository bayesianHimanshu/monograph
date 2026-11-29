"""H5.1's report and score: the verdict rule as PREREG states it, the ceiling marks, and extraction precision and
recall, on synthetic result lines (no API, no database)."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from typing import Any

from monograph.h5_1 import report, score

H = "claude-haiku-5-5"
TYPES = ("M1", "M2", "M3", "M4", "M5", "M6")


def _run(
    arm: str, length: str, split: str, correct: dict[str, list[bool]], usd: str, run_id: str
) -> list[dict[str, Any]]:
    """One configuration's run lines: per type, one question per entry in `correct`."""
    out = []
    for t, hits in correct.items():
        for i, ok in enumerate(hits):
            out.append(
                {
                    "run_id": run_id,
                    "metric": "h5_1.run",
                    "details": {
                        "model": H, "arm": arm, "length": length, "split": split, "script": "s01",
                        "type": t, "question_id": f"{t}-{i}", "correct": ok,
                        "outcome": "correct" if ok else "wrong", "cost_usd": usd, "latency_s": 1.0,
                        "usage": {"input_tokens": 10, "output_tokens": 5}, "answer": {"value": "x"},
                    },
                }
            )  # fmt: skip
    return out


def _ingest(arm: str, length: str, split: str, usd: str, run_id: str) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "metric": "h5_1.prepare",
        "details": {
            "model": H, "arm": arm, "length": length, "split": split, "script": "s01", "step": "extract",
            "turn": 1, "turn_kind": "filler", "cost_usd": usd, "calls": 1,
        },
    }  # fmt: skip


def _all(n_right: int, n: int = 10) -> dict[str, list[bool]]:
    return {t: [i < n_right for i in range(n)] for t in TYPES}


def _records(c3_right: int = 10, c3_ingest: str = "0.10", c0_usd: str = "0.10") -> list[dict[str, Any]]:
    """C0 at 10/10 per type on dev (all types at the ceiling except M3, at 9/10), and a test split."""
    dev_c0 = _all(10)
    dev_c0["M3"] = [*[True] * 9, False]
    out = _run("C0", "L2", "dev", dev_c0, "0.01", "d1")
    for length in ("L1", "L2"):
        out += _run("C0", length, "test", _all(10), c0_usd, f"c0{length}")
        out += _run("C3", length, "test", _all(c3_right), "0.001", f"c3{length}")
        out.append(_ingest("C3", length, "test", c3_ingest, f"c3{length}"))
        out += _run("C3-oracle", length, "test", _all(10), "0.001", f"o{length}")
        out += _run("C1", length, "test", _all(5), "0.001", f"c1{length}")
    return out


def test_ceiling_marks_every_type_c0_answers_at_097_or_more_on_dev() -> None:
    assert report.ceiling_marks(_records()) == ["M1", "M2", "M4", "M5", "M6"]


def test_holds_when_c3_is_cheap_and_as_accurate() -> None:
    v = report.verdicts(_records())
    assert v.p1[0] is True
    assert v.p2[0] is True
    assert v.overall == "H5.1 holds"


def test_fails_when_c3_costs_more_than_a_quarter_of_c0() -> None:
    v = report.verdicts(_records(c3_ingest="10.00"))
    assert v.p1[0] is False
    assert v.overall == "H5.1 fails"


def test_fails_takes_precedence_when_c3_is_far_below_c0() -> None:
    v = report.verdicts(_records(c3_right=8))  # informative type M3: C3 8/10 against C0 10/10
    assert v.p1[0] is True
    assert v.p2[0] is False
    assert v.overall == "H5.1 fails"


def test_partly_holds_when_p2_misses_but_c3_is_within_005() -> None:
    recs = [r for r in _records() if r["details"]["split"] == "dev"]
    for length in ("L1", "L2"):
        c3 = _all(25, n=25)
        if length == "L2":
            c3["M3"][0] = False  # the one informative type: C3 minus C0 is -0.04
        recs += _run("C0", length, "test", _all(25, n=25), "0.10", f"c0{length}")
        recs += _run("C3", length, "test", c3, "0.001", f"c3{length}")
        recs.append(_ingest("C3", length, "test", "0.10", f"c3{length}"))
    v = report.verdicts(recs)
    assert v.p1[0] is True
    assert v.p2[0] is False
    assert v.overall == "H5.1 partly holds"


def test_not_decided_without_test_runs() -> None:
    dev_only = [r for r in _records() if r["details"]["split"] == "dev"]
    assert report.verdicts(dev_only).overall.startswith("Not decided")


def test_p5_needs_c1_strictly_highest() -> None:
    recs = _records()
    for r in recs:
        d = r["details"]
        if d.get("arm") == "C1" and d.get("length") == "L2" and not d.get("correct", True):
            d["outcome"] = "stale"
    assert report.verdicts(recs).p5[0] is True
    assert report.verdicts(_records()).p5[0] is False  # all arms at 0: a tie is not "highest"


def test_render_has_every_section() -> None:
    text = report.render(_records())
    for heading in (
        "## Verdicts", "## Accuracy per type", "## Cost", "### Break-even", "## The crossover: L1 to L2",
        "## Stale answers and retracted facts", "## C3 against C3-oracle: extraction", "## Latency per question",
        "## Worked examples", "## What this means for the PoV",
    ):  # fmt: skip
        assert heading in text
    assert chr(0x2014) not in text


def _script_and_session() -> tuple[Any, Any]:
    e1 = SimpleNamespace(
        id="e1", entity="B-1", attribute="status", canonical="released", valid_from="2026-12-01", kind="assert"
    )
    e2 = SimpleNamespace(
        id="e2", entity="B-1", attribute="status", canonical="on_hold", valid_from="2026-12-02", kind="assert"
    )
    script = SimpleNamespace(events=[e1, e2], turns=[SimpleNamespace(events=["e1"]), SimpleNamespace(events=["e2"])])
    at = datetime(2026, 12, 1, 9)
    turns = (
        SimpleNamespace(number=1, at=at, update=0, text="B-1 released"),
        SimpleNamespace(number=2, at=at.replace(hour=10), update=None, text="filler"),
        SimpleNamespace(number=3, at=at.replace(day=2), update=1, text="B-1 on hold"),
    )
    return script, SimpleNamespace(turns=turns, length="L2")


def _a(value: str, valid_from: str) -> dict[str, Any]:
    return {
        "entity": "B-1", "entity_type": "batch", "attribute": "status", "value": value, "valid_from": valid_from,
        "kind": "assert",
    }  # fmt: skip


def test_extraction_precision_and_recall_count_written_assertions_per_turn() -> None:
    script, session = _script_and_session()
    prepare = [
        {"turn": 1, "assertions": [_a("Released", "2026-12-01")], "dropped": []},
        {"turn": 2, "assertions": [_a("on hold", "2026-12-01")], "dropped": []},  # filler: a false positive
        {"turn": 3, "assertions": [_a("on_hold", "2026-12-02")], "dropped": [{**_a("on_hold", "2026-12-02")}]},
    ]
    s = score.extraction_scores(prepare, script, session)
    assert (s["true_positives"], s["false_positives"], s["gold_events"]) == (1, 1, 2)
    assert s["precision"] == 0.5
    assert s["recall"] == 0.5
    assert s["dropped"] == 1


def test_telling_turns_are_the_asked_attribute_before_the_question() -> None:
    script, session = _script_and_session()
    q = {"at": "2026-12-01T12:00:00", "entity": "B-1", "attribute": "status"}
    assert [t["turn"] for t in score.telling_turns(q, script, session)] == [1]
    q2 = {**q, "attribute": "deviation"}
    assert score.telling_turns(q2, script, session) == []


def test_example_questions_are_fixed_by_id_not_by_results() -> None:
    qs = [{"split": "test", "type": t, "id": f"{t}-{i}"} for t in ("M2", "M3", "M4", "M5", "M1") for i in (3, 1, 2)]
    ids = [q["id"] for q in score.example_questions(qs, "test")]
    assert ids == ["M2-1", "M2-2", "M3-1", "M3-2", "M4-1", "M4-2", "M5-1", "M5-2"]
