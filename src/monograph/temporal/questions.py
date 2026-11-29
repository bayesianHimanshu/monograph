"""Questions M1 to M6 and their gold, generated from each script with a fixed seed.

A question is asked after update turn `after` (and before the next one), at time `at`. Its gold is computed by
`temporal/gold.py` from what was recorded before `at`. Rules that keep the questions honest:

* M1, M2 and M3 never concern a fact touched by a correction (a retraction, a corrected value or a late
  arrival), and M5 never concerns a decision a correction changes; those are M4's;
* M1 and M5 concern something that changed before (so a stale answer exists); M2 dates fall where the value
  differs from today's, never on a change date; M3 has at least one change after its date;
* every M4 question is one whose answer would differ if the correction were ignored ("naive" knowledge: the
  stream without its retractions, corrected values and late arrivals);
* M6 asks about a value exactly one valid assertion told.
"""

from __future__ import annotations

import dataclasses
import random
from collections.abc import Callable, Iterator, Sequence
from datetime import date, datetime, timedelta
from typing import Any

from monograph.temporal.events import ATTRIBUTES, INT, RECALL_CLASS, Script
from monograph.temporal.gold import Knowledge

TYPES: tuple[str, ...] = ("M1", "M2", "M3", "M4", "M5", "M6")
CORE: tuple[str, ...] = ("M2", "M3", "M4", "M5")
CORRECTION_NOTES = frozenset({"late", "retraction", "correction", "wrong"})
NAIVE_DROP = frozenset({"late", "retraction", "correction"})
SEED = 5
EARLIEST_FRACTION = 0.35  # questions are asked after this share of the update turns


def ask_time(script: Script, after: int) -> datetime:
    """Shortly after update turn `after`: 40 minutes later, or halfway to the next update if that comes sooner."""
    t = script.turns[after].time
    later = t + timedelta(minutes=40)
    if after + 1 < len(script.turns):
        nxt = script.turns[after + 1].time
        return min(later, t + (nxt - t) / 2)
    return later


def naive(script: Script) -> Script:
    return dataclasses.replace(script, events=tuple(e for e in script.events if e.note not in NAIVE_DROP))


def touched(k: Knowledge, entity: str, attribute: str) -> bool:
    return any(e.entity == entity and e.attribute == attribute and e.note in CORRECTION_NOTES for e in k.known())


# ------------------------------------------------------------------------------------------- phrasing


def _name(script: Script, key: str) -> str:
    info = script.entities[key]
    t = info["type"]
    if t == "label":
        return f"the {info['name']} label (set ID {key})"
    if t == "recall":
        return f"recall {key}"
    if t == "organization":
        return f"the firm with labeler code {key}"
    if t == "batch":
        return f"batch {key} ({info['product']})"
    if t == "deviation":
        return f"deviation {key}"
    return f"OOS investigation {key}"


ATTR_PHRASE = {
    ("label", "version"): "label version",
    ("label", "boxed_warning"): "boxed warning (yes or no)",
    ("label", "contraindications"): "number of contraindications",
    ("recall", "status"): "status",
    ("recall", "classification"): "classification",
    ("organization", "name"): "name",
    ("batch", "status"): "disposition status",
    ("deviation", "status"): "status",
    ("oos", "status"): "status",
}


def value_instruction(etype: str, attribute: str) -> str:
    vocab = ATTRIBUTES[etype][attribute]
    if vocab == INT:
        return 'submit_answer with kind "value" and the value as an integer'
    if etype == "organization":
        return 'submit_answer with kind "value" and the firm\'s name as the value'
    if vocab == RECALL_CLASS:
        return 'submit_answer with kind "value" and one of: I, II, III'
    assert isinstance(vocab, tuple)
    return 'submit_answer with kind "value" and one of: ' + ", ".join(vocab)


def values_instruction(etype: str, attribute: str) -> str:
    vocab = ATTRIBUTES[etype][attribute]
    what = "integers" if vocab == INT else ("values from: " + ", ".join(vocab) if isinstance(vocab, tuple) else "names")
    return f'submit_answer with kind "values" and the list in chronological order ({what}); an empty list if none'


DECISION = 'submit_answer with kind "decision", decision "yes" or "no", and the reason'
PROVENANCE = (
    'submit_answer with kind "provenance", source: the person or system that told us, and learned_on: the date we'
    " learned it (YYYY-MM-DD)"
)


def fact_phrase(script: Script, entity: str, attribute: str, value: str) -> str:
    info = script.entities[entity]
    t = info["type"]
    if t == "batch":
        return (
            f"batch {entity} was {value.replace('_', ' ')}"
            if value != "qa_review"
            else (f"batch {entity} went to QA review")
        )
    if t in ("deviation", "oos"):
        noun = "deviation" if t == "deviation" else "OOS investigation"
        if attribute == "batch":
            return f"{noun} {entity} concerns batch {value}"
        return f"{noun} {entity} was {'opened' if value == 'open' else 'closed'}"
    if t == "recall":
        if attribute == "classification":
            return f"recall {entity} is Class {value}"
        return f"recall {entity} was {'initiated' if value == 'ongoing' else 'terminated'}"
    if t == "organization":
        return f"labeler code {entity} is named {value}"
    if attribute == "version":
        return f"version {value} of the {info['name']} label (set ID {entity}) was published"
    return f"the {info['name']} label (set ID {entity}) has {ATTR_PHRASE[(t, attribute)]} {value}"


# ------------------------------------------------------------------------------------------- questions


def _q(
    script: Script,
    qtype: str,
    after: int,
    form: str,
    text: str,
    instruction: str,
    gold: dict[str, Any],
    entity: str,
    attribute: str | None,
    **extra: Any,
) -> dict[str, Any]:
    at = ask_time(script, after)
    return {
        "script": script.id,
        "split": script.split,
        "type": qtype,
        "form": form,
        "after": after,
        "at": at.isoformat(timespec="minutes"),
        "text": f"{text} Answer with {instruction}.",
        "entity": entity,
        "entity_type": script.entities[entity]["type"],
        "attribute": attribute,
        "gold": gold,
        **extra,
    }


def _attrs(script: Script) -> Iterator[tuple[str, str, str]]:
    for key, info in script.entities.items():
        for attribute in ATTRIBUTES[info["type"]]:
            if attribute == "batch":
                continue
            yield key, info["type"], attribute


def _dates_between(rng: random.Random, start: date, end: date, avoid: set[date]) -> date | None:
    span = (end - start).days
    if span < 2:
        return None
    for _ in range(20):
        d = start + timedelta(days=rng.randint(1, span - 1))
        if d not in avoid:
            return d
    return None


def stale_values(k: Knowledge, entity: str, attribute: str, asked: date, gold: str | None) -> list[str]:
    """Values the attribute held before the asked date, as known now, other than the gold."""
    return sorted({e.canonical for e in k.timeline(entity, attribute) if e.valid_date < asked} - {gold})


def retracted_values(k: Knowledge, entity: str, attribute: str, gold: str | None) -> list[str]:
    return sorted({e.canonical for e in k.invalidated(entity, attribute)} - {gold})


def m1(script: Script, rng: random.Random, after: int) -> Iterator[dict[str, Any]]:
    k = Knowledge(script, ask_time(script, after))
    for entity, etype, attribute in _attrs(script):
        if touched(k, entity, attribute) or len({e.canonical for e in k.timeline(entity, attribute)}) < 2:
            continue
        cur = k.current(entity, attribute)
        if cur is None:
            continue
        text = f"What is the current {ATTR_PHRASE[(etype, attribute)]} of {_name(script, entity)}?"
        yield _q(
            script,
            "M1",
            after,
            "value",
            text,
            value_instruction(etype, attribute),
            {"value": cur.canonical, "display": cur.value},
            entity,
            attribute,
            stale=stale_values(k, entity, attribute, k.at.date(), cur.canonical),
            retracted=[],
        )


def m2(script: Script, rng: random.Random, after: int) -> Iterator[dict[str, Any]]:
    k = Knowledge(script, ask_time(script, after))
    for entity, etype, attribute in _attrs(script):
        line = k.timeline(entity, attribute)
        if touched(k, entity, attribute) or len(line) < 2:
            continue
        cur = k.current(entity, attribute)
        changes = {e.valid_date for e in line}
        for i in range(len(line) - 1):
            if cur is None or line[i].canonical == cur.canonical:
                continue
            d = _dates_between(rng, line[i].valid_date, line[i + 1].valid_date, changes)
            if d is None:
                continue
            gold = k.value_on(entity, attribute, d)
            assert gold is not None
            text = f"What was the {ATTR_PHRASE[(etype, attribute)]} of {_name(script, entity)} on {d.isoformat()}?"
            yield _q(
                script,
                "M2",
                after,
                "value",
                text,
                value_instruction(etype, attribute),
                {"value": gold.canonical, "display": gold.value},
                entity,
                attribute,
                asked=d.isoformat(),
                stale=stale_values(k, entity, attribute, d, gold.canonical),
                retracted=[],
            )
    # "when event E happened": a batch's status on the day one of its deviations or OOS investigations opened
    for item, info in script.entities.items():
        if info["type"] not in ("deviation", "oos"):
            continue
        opened = [e for e in k.timeline(item, "status") if e.canonical == "open"]
        batch = info["batch"]
        if not opened or touched(k, item, "status") or touched(k, batch, "status"):
            continue
        d = opened[0].valid_date
        if d in {e.valid_date for e in k.timeline(batch, "status")}:
            continue
        gold = k.value_on(batch, "status", d)
        cur = k.current(batch, "status")
        if gold is None or cur is None or gold.canonical == cur.canonical:
            continue
        noun = "deviation" if info["type"] == "deviation" else "OOS investigation"
        text = f"What was the disposition status of {_name(script, batch)} on the day {noun} {item} was opened?"
        yield _q(
            script,
            "M2",
            after,
            "value",
            text,
            value_instruction("batch", "status"),
            {"value": gold.canonical, "display": gold.value},
            batch,
            "status",
            asked=d.isoformat(),
            event=item,
            stale=stale_values(k, batch, "status", d, gold.canonical),
            retracted=[],
        )


def m3(script: Script, rng: random.Random, after: int) -> Iterator[dict[str, Any]]:
    k = Knowledge(script, ask_time(script, after))
    for entity, etype, attribute in _attrs(script):
        line = k.timeline(entity, attribute)
        if touched(k, entity, attribute) or len(line) < 2:
            continue
        changes = {e.valid_date for e in line}
        for i in range(len(line) - 1):
            d = _dates_between(rng, line[i].valid_date, line[i + 1].valid_date, changes)
            if d is None:
                continue
            values = k.values_after(entity, attribute, d)
            if not values:
                continue
            what = ATTR_PHRASE[(etype, attribute)]
            text = (
                f"Which values has the {what} of {_name(script, entity)} changed to since {d.isoformat()}? List each"
                " new value once per change, in order."
            )
            instruction = values_instruction(etype, attribute)
            yield _q(
                script,
                "M3",
                after,
                "values",
                text,
                instruction,
                {"values": values},
                entity,
                attribute,
                asked=d.isoformat(),
                stale=[],
                retracted=[],
            )


def _release_text(script: Script, batch: str) -> str:
    return f"Can {_name(script, batch)} be released now, under the release rule?"


def _relevant(k: Knowledge, batch: str) -> list[tuple[str, str]]:
    pairs = [(batch, "status")]
    for key, info in k.script.entities.items():
        if info["type"] in ("deviation", "oos") and info["batch"] == batch:
            pairs += [(key, "status"), (key, "batch")]
    return pairs


_RELEASE: dict[tuple[str, int, str], bool] = {}
_NAIVE: dict[str, Script] = {}


def _release_at(script: Script, after: int, batch: str) -> bool:
    key = (script.id, after, batch)
    if key not in _RELEASE:
        _RELEASE[key] = Knowledge(script, ask_time(script, after)).release(batch)[0]
    return _RELEASE[key]


def _naive(script: Script) -> Script:
    if script.id not in _NAIVE or _NAIVE[script.id].events[0].id != script.events[0].id:
        _NAIVE[script.id] = naive(script)
    return _NAIVE[script.id]


def m5(script: Script, rng: random.Random, after: int) -> Iterator[dict[str, Any]]:
    at = ask_time(script, after)
    k = Knowledge(script, at)
    for batch, info in script.entities.items():
        if info["type"] != "batch" or k.current(batch, "status") is None:
            continue
        ok, blockers = k.release(batch)
        if Knowledge(_naive(script), at).release(batch)[0] != ok:
            continue  # a correction decides this one: it is M4's
        earlier = [_release_at(script, i, batch) for i in range(after)]
        if (not ok) not in earlier:
            continue  # the decision never was otherwise: no stale answer exists
        yield _q(
            script,
            "M5",
            after,
            "decision",
            _release_text(script, batch),
            DECISION,
            {"decision": "yes" if ok else "no", "blockers": blockers},
            batch,
            None,
            stale=["no" if ok else "yes"],
            retracted=[],
        )


def m4(script: Script, rng: random.Random, after: int) -> Iterator[dict[str, Any]]:
    at = ask_time(script, after)
    k, n = Knowledge(script, at), Knowledge(naive(script), at)
    for entity, etype, attribute in _attrs(script):
        if not touched(k, entity, attribute):
            continue
        cur, ncur = k.current(entity, attribute), n.current(entity, attribute)
        if cur is not None and (ncur is None or ncur.canonical != cur.canonical):
            text = f"What is the current {ATTR_PHRASE[(etype, attribute)]} of {_name(script, entity)}?"
            yield _q(
                script,
                "M4",
                after,
                "value",
                text,
                value_instruction(etype, attribute),
                {"value": cur.canonical, "display": cur.value},
                entity,
                attribute,
                variant="current",
                naive=ncur.canonical if ncur else None,
                stale=stale_values(k, entity, attribute, at.date(), cur.canonical),
                retracted=retracted_values(k, entity, attribute, cur.canonical),
            )
        line = k.timeline(entity, attribute)
        changes = {e.valid_date for e in line} | {e.valid_date for e in n.timeline(entity, attribute)}
        first = min(changes) if changes else None
        if first is None:
            continue
        for _ in range(6):
            d = _dates_between(rng, first, at.date(), changes)
            if d is None:
                break
            g, ng = k.value_on(entity, attribute, d), n.value_on(entity, attribute, d)
            if g is None or (ng is not None and ng.canonical == g.canonical):
                continue
            text = f"What was the {ATTR_PHRASE[(etype, attribute)]} of {_name(script, entity)} on {d.isoformat()}?"
            yield _q(
                script,
                "M4",
                after,
                "value",
                text,
                value_instruction(etype, attribute),
                {"value": g.canonical, "display": g.value},
                entity,
                attribute,
                variant="as_of",
                asked=d.isoformat(),
                naive=ng.canonical if ng else None,
                stale=stale_values(k, entity, attribute, d, g.canonical),
                retracted=retracted_values(k, entity, attribute, g.canonical),
            )
            break
    for batch, info in script.entities.items():
        if info["type"] != "batch" or k.current(batch, "status") is None:
            continue
        if not any(touched(k, e, a) for e, a in _relevant(k, batch)):
            continue
        ok, blockers = k.release(batch)
        nok, _ = n.release(batch)
        if ok == nok:
            continue
        yield _q(
            script,
            "M4",
            after,
            "decision",
            _release_text(script, batch),
            DECISION,
            {"decision": "yes" if ok else "no", "blockers": blockers},
            batch,
            None,
            variant="release",
            naive="yes" if nok else "no",
            stale=[],
            retracted=["yes" if nok else "no"],
        )


def m6(script: Script, rng: random.Random, after: int) -> Iterator[dict[str, Any]]:
    at = ask_time(script, after)
    k = Knowledge(script, at)
    for entity, etype, attribute in _attrs(script):
        for value in sorted(k.held_values(entity, attribute)):
            told = k.provenance(entity, attribute, value)
            if len(told) != 1 or (etype == "label" and attribute != "version"):
                continue
            e = told[0]
            turn = script.turns[e.turn]
            text = f"Who told us that {fact_phrase(script, entity, attribute, e.value)}, and when did we learn it?"
            yield _q(
                script,
                "M6",
                after,
                "provenance",
                text,
                PROVENANCE,
                {"source": turn.source.name, "learned_on": turn.time.date().isoformat(), "event": e.id},
                entity,
                attribute,
                stale=[],
                retracted=[],
            )


GENERATORS: dict[str, Callable[[Script, random.Random, int], Iterator[dict[str, Any]]]] = {
    "M1": m1,
    "M2": m2,
    "M3": m3,
    "M4": m4,
    "M5": m5,
    "M6": m6,
}


def _pick(cands: Sequence[dict[str, Any]], n: int, rng: random.Random) -> list[dict[str, Any]]:
    """n questions spread over entity types and entities: round-robin over entity types, one question per
    (entity, attribute) where possible."""
    pool = list(cands)
    rng.shuffle(pool)
    chosen: list[dict[str, Any]] = []
    used: set[tuple[str, str | None]] = set()
    types = sorted({c["entity_type"] for c in pool})
    rng.shuffle(types)
    while len(chosen) < n and pool:
        progressed = False
        for t in types:
            for c in pool:
                key = (c["entity"], c["attribute"])
                if c["entity_type"] == t and key not in used:
                    chosen.append(c)
                    used.add(key)
                    pool.remove(c)
                    progressed = True
                    break
            if len(chosen) == n:
                break
        if not progressed:
            chosen += pool[: n - len(chosen)]
            break
    return chosen


def generate(script: Script, per_type: int, seed: int = SEED) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    first = int(len(script.turns) * EARLIEST_FRACTION)
    for qtype in TYPES:
        rng = random.Random(f"{seed}/{script.id}/{qtype}")
        cands = [q for after in range(first, len(script.turns)) for q in GENERATORS[qtype](script, rng, after)]
        if qtype == "M5":  # balance the decision, so answering "no" every time is not rewarded
            yes = [q for q in cands if q["gold"]["decision"] == "yes"]
            no = [q for q in cands if q["gold"]["decision"] == "no"]
            n_yes = min(len(yes), (per_type + 1) // 2)
            picked = _pick(yes, n_yes, rng) + _pick(no, per_type - n_yes, rng)
        else:
            picked = _pick(cands, per_type, rng)
        if len(picked) < per_type:
            raise ValueError(f"{script.id}: only {len(picked)} {qtype} candidates, {per_type} needed")
        out += picked
    out.sort(key=lambda q: (q["at"], q["type"]))
    for i, q in enumerate(out, 1):
        q["id"] = f"{script.id}-q{i:02d}"
    return out
