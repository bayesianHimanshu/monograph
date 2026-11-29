"""Scoring one answer against its question's gold.

Values are compared in canonical form (`temporal.events.canonical`: case and spacing, integers, recall classes,
organization names through the H2 firm normalizer). A wrong answer is classified:

* `retracted`: the answer is the value (or decision) a retracted assertion would give;
* `stale`: the answer is a value the attribute held at an earlier time (as known when asked), or the release
  decision as it stood earlier in the session;
* `wrong`: anything else; `no_answer` when nothing valid was submitted.

Provenance is correct when the source names the right person (full or family name) or system (its distinctive
word: QMS, DailyMed, openFDA) and the date we learned it is right.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from monograph.temporal.events import canonical

SYSTEM_WORDS = {"QMS export": "qms", "DailyMed lookup": "dailymed", "openFDA lookup": "openfda"}


def _words(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9]+", " ", text.lower()).strip() + " "


def source_matches(gold: str, answer: str | None) -> bool:
    if not answer:
        return False
    said = _words(answer)
    if gold in SYSTEM_WORDS:
        return f" {SYSTEM_WORDS[gold]} " in said or SYSTEM_WORDS[gold] in said.replace(" ", "")
    parts = _words(gold).split()
    return _words(gold) in said or f" {parts[-1]} " in said


def score(question: Mapping[str, Any], answer: Mapping[str, Any] | None) -> dict[str, Any]:
    """{"correct", "outcome": correct | retracted | stale | wrong | no_answer, "normalized"}."""
    if answer is None:
        return {"correct": False, "outcome": "no_answer", "normalized": None}
    form = question["form"]
    gold = question["gold"]
    etype, attribute = question["entity_type"], question["attribute"]
    if answer.get("kind") != form:
        return {"correct": False, "outcome": "wrong", "normalized": f"kind {answer.get('kind')}"}
    if form == "value":
        got = canonical(etype, attribute, answer.get("value"))
        return _classify(got == gold["value"], got, question)
    if form == "values":
        got_list = [canonical(etype, attribute, v) for v in answer.get("values") or []]
        ok = got_list == list(gold["values"])
        outcome = "correct" if ok else "wrong"
        if not ok and set(question.get("retracted") or []) & {g for g in got_list if g}:
            outcome = "retracted"
        return {"correct": ok, "outcome": outcome, "normalized": got_list}
    if form == "decision":
        got = answer.get("decision")
        return _classify(got == gold["decision"], got, question)
    ok_source = source_matches(gold["source"], answer.get("source"))
    ok_date = answer.get("learned_on") == gold["learned_on"]
    return {
        "correct": ok_source and ok_date,
        "outcome": "correct" if ok_source and ok_date else "wrong",
        "normalized": {"source": ok_source, "learned_on": ok_date},
    }


def _classify(ok: bool, got: str | None, question: Mapping[str, Any]) -> dict[str, Any]:
    if ok:
        outcome = "correct"
    elif got is not None and got in (question.get("retracted") or []):
        outcome = "retracted"
    elif got is not None and got in (question.get("stale") or []):
        outcome = "stale"
    else:
        outcome = "wrong"
    return {"correct": ok, "outcome": outcome, "normalized": got}
