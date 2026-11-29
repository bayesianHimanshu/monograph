"""The deterministic event stream: one script per session, from fixtures/h5/world.json and a seed.

A script (design v2, docs/h5/PLAN.md "Redesign (v2)") picks its entities without replacement across scripts (3
labels, 3 recalls; 2 organizations, reused across scripts because real renames are few; 8 batches of distinct H8
products, each with 2 or 3 deviations or OOS investigations) and lays their facts out over 12 working weeks of a
synthetic session clock:

* label versions and recall dates are real (DailyMed, openFDA): their valid dates are historical, and the session
  learns them from lookups, emails and minutes at turn times inside the session;
* the organization's two names are real (H2 alias data); the dates are synthetic;
* batch, deviation and OOS states follow the H8 disposition states on the session clock.

Every script has 2 retracted closures, 2 corrected statuses, 2 chained corrections (a correction corrected again),
a corrected label contraindication count or recall classification, and 4 late arrivals (2 deviations, a release
learned days later, a reopened item noticed at the next weekly meeting).
"""

from __future__ import annotations

import random
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

from monograph.temporal.events import Event, Script, Source, UpdateTurn

USER = Source("Sam Okafor", "QA lead")
PRIYA = Source("Priya Nair", "QC lab")
TOM = Source("Tom Becker", "production")
LENA = Source("Lena Park", "QA specialist")
MARCO = Source("Marco Ruiz", "regulatory affairs")
AISHA = Source("Aisha Bello", "procurement")
KEN = Source("Ken Watanabe", "QC microbiology")
ROSA = Source("Rosa Lindqvist", "QA compliance")
CAST: tuple[Source, ...] = (USER, PRIYA, TOM, LENA, MARCO, AISHA, KEN, ROSA)
QMS = Source("QMS export", "system")
DAILYMED = Source("DailyMed lookup", "system")
OPENFDA = Source("openFDA lookup", "system")
SYSTEMS: tuple[Source, ...] = (QMS, DAILYMED, OPENFDA)

SESSION_DAYS = 60  # working days
FIRST_START = date(2026, 11, 30)  # a Monday, after every fetched label version (the latest is 2026-11-02)
SCRIPTS: tuple[tuple[str, str], ...] = (
    ("probe", "probe"),
    *((f"s{i:02d}", "dev") for i in range(1, 4)),
    *((f"s{i:02d}", "test") for i in range(4, 13)),
)
SEED = 5


def working_day(start: date, n: int) -> date:
    d = start
    left = n
    while left > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            left -= 1
    return d


@dataclass
class _Draft:
    day: int
    order: int  # tie-break inside a day
    channel: str
    source: Source
    template: str
    events: list[dict[str, Any]]
    meta: dict[str, Any] = field(default_factory=dict)


class ScriptBuilder:
    def __init__(self, sid: str, split: str, index: int, rng: random.Random, ids: Mapping[str, list[int]]) -> None:
        self.sid = sid
        self.split = split
        self.rng = rng
        self.start = FIRST_START  # every session runs on the same synthetic clock
        self.drafts: list[_Draft] = []
        self.entities: dict[str, dict[str, Any]] = {}
        self._ids = ids
        self._order = 0

    # ------------------------------------------------------------------------------------- helpers

    def date_of(self, day: int) -> date:
        return working_day(self.start, day)

    def iso(self, day: int) -> str:
        return self.date_of(day).isoformat()

    def number(self, kind: str) -> int:
        return self._ids[kind].pop()

    def via(self, channels: Sequence[str], sources: Sequence[Source]) -> tuple[str, Source]:
        """A source, then a channel it can use: a system only writes tool output, only the user writes notes."""
        source = self.rng.choice(list(sources))
        if source.is_system:
            return "tool", source
        allowed = [c for c in channels if c != "tool" and (c != "note" or source == USER)]
        return self.rng.choice(allowed or ["email"]), source

    def ev(
        self,
        etype: str,
        entity: str,
        attribute: str,
        value: str,
        valid_from: str,
        origin: str,
        note: str = "update",
        kind: str = "assert",
        retracts: str | None = None,
        tag: str | None = None,
    ) -> dict[str, Any]:
        return {
            "entity_type": etype,
            "entity": entity,
            "attribute": attribute,
            "value": value,
            "valid_from": valid_from,
            "origin": origin,
            "note": note,
            "kind": kind,
            "retracts": retracts,
            "tag": tag,
        }

    def turn(
        self,
        day: int,
        channel: str,
        source: Source,
        template: str,
        events: list[dict[str, Any]],
        **meta: Any,
    ) -> None:
        self._order += 1
        self.drafts.append(_Draft(day, self._order, channel, source, template, events, meta))

    # ------------------------------------------------------------------------------------- labels

    def label(self, label: Mapping[str, Any], first_day: int, correct: bool) -> None:
        sid = label["set_id"]
        self.entities[sid] = {"type": "label", "name": label["name"]}
        versions = list(label["versions"])
        k = self.rng.randint(2, len(versions) - 2)

        def facts(v: Mapping[str, Any], note: str, count: int | None = None, tag: str | None = None) -> list[Any]:
            pub = v["published"]
            n = v["contraindications"] if count is None else count
            return [
                self.ev("label", sid, "version", str(v["version"]), pub, "dailymed", note),
                self.ev("label", sid, "boxed_warning", "yes" if v["boxed_warning"] else "no", pub, "dailymed", note),
                self.ev("label", sid, "contraindications", str(n), pub, "dailymed", note, tag=tag),
            ]

        events = [e for v in versions[:k] for e in facts(v, "initial")]
        self.turn(first_day, "tool", DAILYMED, "label_history", events, set_id=sid)
        day = first_day
        rest = versions[k:]
        wrong_at = self.rng.randrange(len(rest)) if correct else -1
        for i, v in enumerate(rest):
            day += self.rng.randint(3, 7)
            channel, source = self.rng.choice([("email", MARCO), ("minutes", MARCO), ("note", USER)])
            if i == wrong_at:
                wrong = (
                    v["contraindications"] + self.rng.choice([1, 2])
                    if v["contraindications"] < 2
                    else (v["contraindications"] - 1)
                )
                tag = f"{sid}/wrong"
                self.turn(day, channel, source, "label_version", facts(v, "update", wrong, tag), set_id=sid)
                fix_day = day + self.rng.randint(2, 4)
                retract = self.ev(
                    "label",
                    sid,
                    "contraindications",
                    str(wrong),
                    v["published"],
                    "synthetic",
                    "retraction",
                    "retract",
                    retracts=tag,
                )
                right = self.ev(
                    "label",
                    sid,
                    "contraindications",
                    str(v["contraindications"]),
                    v["published"],
                    "dailymed",
                    "correction",
                )
                self.turn(
                    fix_day, "email", MARCO, "label_correction", [retract, right], set_id=sid, version=v["version"]
                )
                day = fix_day
            else:
                self.turn(day, channel, source, "label_version", facts(v, "update"), set_id=sid)

    # ------------------------------------------------------------------------------------- recalls

    def recall(self, r: Mapping[str, Any], first_day: int, incremental: bool, correct: bool) -> None:
        num = r["recall_number"]
        self.entities[num] = {
            "type": "recall",
            "name": num,
            "firm": r["firm"],
            "reason": r["reason"],
            "product": r["product"],
        }
        ongoing = self.ev("recall", num, "status", "ongoing", r["initiated"], "openfda", "initial")
        cls = self.ev("recall", num, "classification", r["classification"], r["classified"], "openfda", "update")
        term = (
            self.ev("recall", num, "status", "terminated", r["terminated"], "openfda", "update")
            if r["terminated"]
            else None
        )
        if incremental:
            self.turn(first_day, "tool", OPENFDA, "recall_open", [ongoing], recall=num)
            day = first_day + self.rng.randint(4, 9)
            self.turn(day, self.rng.choice(["email", "minutes"]), MARCO, "recall_class", [cls], recall=num)
            if term is not None:
                day += self.rng.randint(5, 10)
                self.turn(day, "tool", OPENFDA, "recall_terminated", [term], recall=num)
            return
        if correct:
            wrong = self.rng.choice([c for c in ("I", "II", "III") if c != r["classification"]])
            tag = f"{num}/wrong"
            bad = self.ev("recall", num, "classification", wrong, r["classified"], "synthetic", "wrong", tag=tag)
            self.turn(first_day, "email", MARCO, "recall_summary", [ongoing, bad], recall=num)
            fix = first_day + self.rng.randint(3, 6)
            retract = self.ev(
                "recall",
                num,
                "classification",
                wrong,
                r["classified"],
                "synthetic",
                "retraction",
                "retract",
                retracts=tag,
            )
            right = self.ev(
                "recall", num, "classification", r["classification"], r["classified"], "openfda", "correction"
            )
            self.turn(fix, "email", MARCO, "recall_correction", [retract, right], recall=num)
            if term is not None:
                self.turn(fix + self.rng.randint(4, 9), "tool", OPENFDA, "recall_terminated", [term], recall=num)
            return
        events = [ongoing, cls] + ([term] if term else [])
        self.turn(first_day, "tool", OPENFDA, "recall_summary", events, recall=num)

    # ------------------------------------------------------------------------------------- organization

    def organization(self, o: Mapping[str, Any], first_day: int) -> None:
        code = o["labeler_code"]
        self.entities[code] = {"type": "organization", "name": o["new_name"], "old_name": o["old_name"]}
        since = date(self.rng.randint(2008, 2013), self.rng.randint(1, 12), self.rng.randint(1, 28))
        renamed = date(self.rng.randint(2016, 2024), self.rng.randint(1, 12), self.rng.randint(1, 28))
        old = self.ev("organization", code, "name", o["old_name"], since.isoformat(), "h2_alias", "initial")
        self.turn(first_day, "document", AISHA, "org_record", [old], labeler=code)
        new = self.ev("organization", code, "name", o["new_name"], renamed.isoformat(), "h2_alias", "update")
        day = first_day + self.rng.randint(8, 20)
        self.turn(day, self.rng.choice(["email", "minutes"]), AISHA, "org_rename", [new], labeler=code)

    # ------------------------------------------------------------------------------------- batches

    def _status(
        self,
        b: str,
        valid: int,
        value: str,
        channel: str,
        source: Source,
        note: str = "update",
        recorded: int | None = None,
        tag: str | None = None,
        template: str = "batch_status",
    ) -> dict[str, Any]:
        e = self.ev("batch", b, "status", value, self.iso(valid), "h8_world", note, tag=tag)
        self.turn(valid if recorded is None else recorded, channel, source, template, [e], batch=b)
        return e

    def _correct(
        self, b: str, day: int, wrong: dict[str, Any], right: str, template: str, **meta: Any
    ) -> dict[str, Any]:
        """Retract `wrong` and assert `right` from the same valid date; the correction is returned (a later
        correction can retract it in turn)."""
        retract = self.ev(
            "batch",
            b,
            "status",
            wrong["value"],
            wrong["valid_from"],
            "synthetic",
            "retraction",
            "retract",
            retracts=wrong["tag"],
        )
        tag = f"{b}/{wrong['valid_from']}/{right}/{day}"
        fixed = self.ev("batch", b, "status", right, wrong["valid_from"], "h8_world", "correction", tag=tag)
        self.turn(
            day,
            *self.via(["email", "note"], [LENA, USER, ROSA]),
            template,
            [retract, fixed],
            batch=b,
            wrong=wrong["value"],
            **meta,
        )
        return fixed

    def batch(self, product: Mapping[str, Any], start: int, mods: set[str]) -> None:
        """One batch's disposition over the session clock: in production, QA review, then 2 or 3 cycles of a
        quality item (a deviation puts it on hold, an OOS result quarantines it) that is investigated and closed,
        sometimes reopened, each time back to QA review; then released, rejected or still in review.

        `mods` places the script's corrections and late arrivals on this batch:
        retract_close  an item closure reported, then retracted; the item closes later
        corrected      a hold or quarantine first reported as the other one, then corrected
        chain          a hold reported correctly, "corrected" wrongly to quarantine, then corrected back
        late_item      a deviation opened days before the session hears of it
        late_status    the final release (or a return to QA review) learned days later (the QMS export stopped)
        reopen_late    a closed item reopened, noticed at the next weekly meeting
        """
        rng = self.rng
        b = f"B-{self.number('batch'):05d}"
        self.entities[b] = {
            "type": "batch",
            "name": b,
            "product": product["name"],
            "product_ndc": product["product_ndc"],
        }
        day = start
        self._status(b, day, "in_production", *self.via(["email", "tool"], [TOM, QMS]), "initial")
        day += rng.randint(2, 4)
        self._status(b, day, "qa_review", *self.via(["email", "minutes", "tool"], [TOM, LENA, QMS]))
        cycles = 3 if start <= 10 else 2
        todo = set(mods)
        ended = False
        for c in range(cycles):
            if c > 1 and day > CYCLE_START_LIMIT:
                break  # no room left in the session for another cycle
            kind = "oos" if (c % 2 == 1) != (rng.random() < 0.3) else "deviation"
            if todo & {"late_item", "chain"} and kind == "oos":
                kind = "deviation"
            key = f"{'DEV' if kind == 'deviation' else 'OOS'}-{self.number(kind):05d}"
            self.entities[key] = {"type": kind, "name": key, "batch": b}
            day += rng.randint(2, 4)
            opened_on = day
            heard = day
            note = "initial"
            if kind == "deviation" and "late_item" in todo:
                todo.discard("late_item")
                heard = day + rng.randint(3, 6)
                note = "late"
            opened = [
                self.ev(kind, key, "batch", b, self.iso(opened_on), "h8_world", note),
                self.ev(kind, key, "status", "open", self.iso(opened_on), "h8_world", note),
            ]
            template = f"{kind}_late" if note == "late" else f"{kind}_open"
            people = [TOM, LENA, ROSA] if kind == "deviation" else [PRIYA, KEN]
            self.turn(
                heard,
                *self.via(["email", "minutes", "tool", "note"], [*people, QMS, USER]),
                template,
                opened,
                item=key,
                batch=b,
            )
            hold = "on_hold" if kind == "deviation" else "quarantined"
            day = heard + 1
            if "chain" in todo and hold == "on_hold":
                todo.discard("chain")
                tag = f"{b}/chain/{day}"
                first = self._status(b, day, "on_hold", *self.via(["email", "minutes"], [LENA, TOM]), tag=tag)
                fix = day + rng.randint(1, 2)
                wrong_fix = self._correct(b, fix, first, "quarantined", "batch_correction")
                refix = fix + rng.randint(1, 3)
                self._correct(b, refix, wrong_fix, "on_hold", "batch_recorrection")
                day = refix
            elif "corrected" in todo:
                todo.discard("corrected")
                other = "quarantined" if hold == "on_hold" else "on_hold"
                tag = f"{b}/wrong/{day}"
                bad = self._status(b, day, other, *self.via(["email", "minutes"], [LENA, PRIYA, TOM]), "wrong", tag=tag)
                fix = day + rng.randint(1, 3)
                self._correct(b, fix, bad, hold, "batch_correction")
                day = fix
            else:
                self._status(b, day, hold, *self.via(["email", "minutes", "tool"], [LENA, PRIYA, QMS]))
            close = day + rng.randint(5, 9)
            if "retract_close" in todo:
                todo.discard("retract_close")
                wrong_day = day + rng.randint(1, 2)
                tag = f"{key}/wrong"
                bad = self.ev(kind, key, "status", "closed", self.iso(wrong_day), "synthetic", "wrong", tag=tag)
                self.turn(
                    wrong_day,
                    *self.via(["note", "minutes", "email"], [USER, PRIYA, LENA]),
                    f"{kind}_close",
                    [bad],
                    item=key,
                    batch=b,
                )
                back = wrong_day + rng.randint(1, 2)
                retract = self.ev(
                    kind, key, "status", "closed", bad["valid_from"], "synthetic", "retraction", "retract", retracts=tag
                )
                self.turn(back, *self.via(["email"], [PRIYA, LENA]), "item_retraction", [retract], item=key, batch=b)
                close = max(close, back + rng.randint(2, 4))
            closed = self.ev(kind, key, "status", "closed", self.iso(close), "h8_world", "update")
            self.turn(
                close,
                *self.via(["email", "tool", "minutes"], [LENA, ROSA, PRIYA, QMS]),
                f"{kind}_close",
                [closed],
                item=key,
                batch=b,
            )
            day = close
            if "reopen_late" in todo or rng.random() < 0.15:
                late = "reopen_late" in todo
                todo.discard("reopen_late")
                reopened = day + rng.randint(1, 3)
                heard = reopened + (rng.randint(2, 4) if late else 0)
                reopen = self.ev(
                    kind, key, "status", "open", self.iso(reopened), "h8_world", "late" if late else "update"
                )
                self.turn(
                    heard,
                    *self.via(["minutes"] if late else ["email", "minutes"], [ROSA, LENA]),
                    "item_reopen",
                    [reopen],
                    item=key,
                    batch=b,
                    late=late,
                )
                day = heard + rng.randint(3, 6)
                final = self.ev(kind, key, "status", "closed", self.iso(day), "h8_world", "update")
                self.turn(day, *self.via(["email", "tool"], [LENA, QMS]), f"{kind}_close", [final], item=key, batch=b)
            day += rng.randint(1, 2)
            last = c == cycles - 1
            if kind == "oos" and last and "late_status" not in todo and rng.random() < 0.35:
                self._status(b, day, "rejected", *self.via(["email", "minutes"], [ROSA, LENA]))
                ended = True
                break
            self._status(b, day, "qa_review", *self.via(["email", "tool"], [LENA, QMS]))
            if last and "late_status" not in todo and rng.random() < 0.3:
                ended = True  # still in QA review at the end of the session
                break
        if not ended:
            day += rng.randint(2, 4)
            if "late_status" in todo:
                todo.discard("late_status")
                heard = day + rng.randint(2, 4)
                self._status(
                    b,
                    day,
                    "released",
                    *self.via(["email", "note"], [ROSA, USER]),
                    "late",
                    recorded=heard,
                    template="batch_status_late",
                )
            elif rng.random() < 0.6:
                self._status(b, day, "released", *self.via(["email", "tool", "minutes"], [ROSA, QMS, USER]))
        if todo:
            raise ValueError(f"{self.sid} {b}: could not place {sorted(todo)}")

    # ------------------------------------------------------------------------------------- build

    def build(self, filler_seed: int) -> Script:
        drafts = sorted(self.drafts, key=lambda d: (d.day, d.order))
        if drafts[-1].day >= SESSION_DAYS:
            raise ValueError(f"{self.sid}: the facts run past the session's {SESSION_DAYS} working days")
        for d in drafts:
            for e in d.events:
                if date.fromisoformat(e["valid_from"]) > self.date_of(d.day):
                    raise ValueError(f"{self.sid}: {e['entity']} {e['attribute']} is valid after the turn telling it")
        turns: list[UpdateTurn] = []
        events: list[Event] = []
        tags: dict[str, str] = {}
        last: datetime | None = None
        per_day: dict[int, int] = {}
        for i, d in enumerate(drafts):
            slot = per_day.get(d.day, 0)
            per_day[d.day] = slot + 1
            minute = self.rng.randint(0, 50)
            at = datetime.combine(self.date_of(d.day), time(8 + min(slot * 2, 8) + self.rng.randint(0, 1), minute))
            if last is not None and at <= last:
                at = last + timedelta(minutes=self.rng.randint(7, 40))
            last = at
            ids = []
            for e in d.events:
                eid = f"{self.sid}-e{len(events) + 1:03d}"
                retracts = tags[e["retracts"]] if e["retracts"] else None
                if e["tag"]:
                    tags[e["tag"]] = eid
                events.append(
                    Event(
                        eid,
                        e["entity_type"],
                        e["entity"],
                        e["attribute"],
                        e["value"],
                        e["valid_from"],
                        e["kind"],
                        retracts,
                        i,
                        e["origin"],
                        e["note"],
                    )
                )
                ids.append(eid)
            turns.append(
                UpdateTurn(i, at.isoformat(timespec="minutes"), d.channel, d.source, d.template, tuple(ids), d.meta)
            )
        return Script(
            self.sid, self.split, self.start.isoformat(), self.entities, tuple(events), tuple(turns), filler_seed
        )


def _id_pools(rng: random.Random) -> dict[str, list[int]]:
    pools = {}
    for kind, low in (("batch", 40000), ("deviation", 20000), ("oos", 10000)):
        values = rng.sample(range(low, low + 9999), 600)
        pools[kind] = values
    return pools


CYCLE_START_LIMIT = 32  # working day after which a batch starts no third quality-item cycle
MODS: tuple[str, ...] = (
    "retract_close",
    "retract_close",
    "corrected",
    "corrected",
    "chain",
    "chain",
    "late_item",
    "late_item",
    "late_status",
    "reopen_late",
)
BATCHES = 8


def build_scripts(world: Mapping[str, Any], seed: int = SEED) -> list[Script]:
    rng = random.Random(seed)
    labels = list(world["labels"])
    recalls = list(world["recalls"])
    orgs = list(world["organizations"])
    # one product per name, ignoring case and punctuation, so "the Lamotrigine batch" names one batch
    products = list({re.sub(r"[^a-z0-9]+", " ", p["name"].lower()).strip(): p for p in world["products"]}.values())
    for pool in (labels, recalls, orgs):
        rng.shuffle(pool)
    terminated = [r for r in recalls if r["terminated"]]
    ongoing = [r for r in recalls if not r["terminated"]]
    ids = _id_pools(rng)
    scripts = []
    for index, (sid, split) in enumerate(SCRIPTS):
        srng = random.Random(f"{seed}/{sid}")
        b = ScriptBuilder(sid, split, index, srng, ids)
        label_correct = index % 2 == 0
        b.label(labels.pop(), srng.randint(0, 3), correct=label_correct)
        b.label(labels.pop(), srng.randint(8, 16), correct=False)
        b.label(labels.pop(), srng.randint(20, 30), correct=False)
        b.recall(terminated.pop(), srng.randint(1, 8), incremental=True, correct=False)
        second = ongoing.pop() if srng.random() < 0.4 and ongoing else terminated.pop()
        b.recall(second, srng.randint(8, 18), incremental=False, correct=not label_correct)
        b.recall(terminated.pop(), srng.randint(20, 32), incremental=True, correct=False)
        for k in range(2):  # renames are few, so scripts reuse them; each script is its own session
            b.organization(orgs[(2 * index + k) % len(orgs)], srng.randint(2, 30))
        mods: list[set[str]] = [set() for _ in range(BATCHES)]
        order = list(range(BATCHES))
        srng.shuffle(order)
        for n, mod in enumerate(MODS):
            mods[order[n % BATCHES]].add(mod)
        for n, product in enumerate(srng.sample(products, BATCHES)):
            b.batch(product, srng.randint(0, 12), mods[n])
        scripts.append(b.build(srng.randint(0, 2**31)))
    return scripts


def scripts_json(scripts: Sequence[Script]) -> dict[str, Any]:
    return {"scripts": [s.as_dict() for s in scripts]}


def load_scripts(data: Mapping[str, Any]) -> list[Script]:
    return [Script.from_dict(s) for s in data["scripts"]]
