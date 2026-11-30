"""`monograph h5_1 score`: what the report needs beyond the run lines, appended to results/h5_1 so the report reads
the JSONL alone.

* `h5_1.extraction`: for each C3 session of the latest run of a configuration, extraction precision and recall
  against the stream's events, matched per turn on (entity, attribute, canonical value, `valid_from`, kind), counting
  the assertions written to the log (an assertion dropped by the repair checks or by the log is not written), and the
  repair rounds used;
* `h5_1.example`: for two questions per core type (M2 to M5), fixed before any result (the first two of each type in
  question-ID order), the update turns before the question that told its entity's asked attribute, so the report can
  show them beside each arm's answer.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from typing import Any

from monograph.h5_1 import cost
from monograph.sessions.generate import Session
from monograph.temporal.events import Script, canonical

CORE: tuple[str, ...] = ("M2", "M3", "M4", "M5")
EXAMPLES_PER_TYPE = 2
FactKey = tuple[str, str, str | None, str, str]


def _fact(d: Mapping[str, Any]) -> FactKey:
    return (
        str(d["entity"]),
        str(d["attribute"]),
        canonical(str(d["entity_type"]), str(d["attribute"]), d["value"]),
        str(d["valid_from"]),
        str(d["kind"]),
    )


def _written(d: Mapping[str, Any]) -> Counter[FactKey]:
    """The facts of one prepare line's assertions that reached the log."""
    got = Counter(_fact(a) for a in d["assertions"])
    return got - Counter(_fact(x) for x in d["dropped"])


def extraction_scores(prepare: Sequence[Mapping[str, Any]], script: Script, session: Session) -> dict[str, Any]:
    """Precision and recall of one session's written assertions against the stream's events, per turn."""
    events = {e.id: e for e in script.events}
    turn_update = {t.number: t.update for t in session.turns if t.update is not None}
    tp = fp = gold_total = dropped = invalid = 0
    rounds: Counter[str] = Counter()
    for d in prepare:
        got = _written(d)
        gold: Counter[FactKey] = Counter()
        u = turn_update.get(int(d["turn"]))
        if u is not None:
            for i in script.turns[u].events:
                e = events[i]
                gold[(e.entity, e.attribute, e.canonical, e.valid_from, e.kind)] += 1
        hit = sum((got & gold).values())
        tp += hit
        fp += sum(got.values()) - hit
        gold_total += sum(gold.values())
        rounds["pydantic"] += int(d.get("pydantic_rounds", 0))
        rounds["shacl"] += int(d.get("shacl_rounds", 0))
        dropped += len(d["dropped"])
        invalid += d.get("invalid") is not None
    return {
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / gold_total if gold_total else None,
        "true_positives": tp,
        "false_positives": fp,
        "gold_events": gold_total,
        "pydantic_rounds": rounds["pydantic"],
        "shacl_rounds": rounds["shacl"],
        "dropped": dropped,
        "invalid_turns": invalid,
        "turns": len(prepare),
    }


def c3_sessions(records: Iterable[Mapping[str, Any]], split: str) -> dict[cost.Key, dict[str, list[Mapping[str, Any]]]]:
    """The extraction prepare lines of each C3 configuration's latest run, by script."""
    out: dict[cost.Key, dict[str, list[Mapping[str, Any]]]] = {}
    for r in cost.latest_runs(records, split):
        d = r["details"]
        if r["metric"] == f"{cost.METRIC}.prepare" and d.get("step") == "extract":
            out.setdefault(cost.key(d), {}).setdefault(str(d["script"]), []).append(d)
    return out


def example_questions(questions: Sequence[Mapping[str, Any]], split: str) -> list[Mapping[str, Any]]:
    """Two questions per core type, the first of each type in question-ID order (fixed, chosen without results)."""
    out: list[Mapping[str, Any]] = []
    for t in CORE:
        mine = sorted((q for q in questions if q["split"] == split and q["type"] == t), key=lambda q: str(q["id"]))
        out += mine[:EXAMPLES_PER_TYPE]
    return out


def telling_turns(q: Mapping[str, Any], script: Script, session: Session) -> list[dict[str, Any]]:
    """The update turns before the question that told its entity's asked attribute (the turns the answer rests on),
    in turn order."""
    at = datetime.fromisoformat(str(q["at"]))
    events = {e.id: e for e in script.events}
    entity, attribute = str(q["entity"]), str(q["attribute"])
    out = []
    for t in session.turns:
        if t.at >= at or t.update is None:
            continue
        told = [events[i] for i in script.turns[t.update].events]
        if any(e.entity == entity and e.attribute == attribute for e in told):
            out.append({"turn": t.number, "at": t.at.isoformat(), "text": t.text})
    return out


def example_line(q: Mapping[str, Any], script: Script, session: Session) -> dict[str, Any]:
    return {
        "split": q["split"],
        "length": session.length,
        "question_id": q["id"],
        "type": q["type"],
        "question": q["text"],
        "gold": q["gold"],
        "turns": telling_turns(q, script, session),
    }
