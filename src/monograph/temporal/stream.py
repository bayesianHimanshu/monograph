"""The deterministic event stream: one script per session, from fixtures/h5/world.json and a seed.

A script picks its entities without replacement across scripts (2 labels, 2 recalls, 1 organization, 3 batches of
H8 products with their deviations and OOS investigations) and lays their facts out over 8 working weeks of a
synthetic session clock:

* label versions and recall dates are real (DailyMed, openFDA): their valid dates are historical, and the session
  learns them from lookups, emails and minutes at turn times inside the session;
* the organization's two names are real (H2 alias data); the dates are synthetic;
* batch, deviation and OOS states follow the H8 disposition states on the session clock.

Every script has at least four corrections: a retracted OOS closure, a corrected batch status, a late-arriving
deviation (valid days before the session hears of it), and either a corrected label contraindication count or a
corrected recall classification.
"""

from __future__ import annotations

import random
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

SESSION_DAYS = 40  # working days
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

    def batch(self, product: Mapping[str, Any], profile: str) -> None:
        """One batch's disposition on the session clock. Profiles:
        hold:       a deviation puts it on hold; the hold is first reported wrongly as on hold when it was
                    quarantined (a corrected status); the deviation closes; QA review; released or not yet.
        oos:        an OOS result; the OOS is reported closed, then the closure is retracted; it closes later.
        late:       a deviation opened days before the session hears of it (late-arriving), then closed.
        """
        rng = self.rng
        b = f"B-{self.number('batch'):05d}"
        self.entities[b] = {
            "type": "batch",
            "name": b,
            "product": product["name"],
            "product_ndc": product["product_ndc"],
        }
        day = rng.randint(0, 4)

        def status(
            d: int,
            value: str,
            channel: str,
            source: Source,
            note: str = "update",
            tag: str | None = None,
            template: str = "batch_status",
            **meta: Any,
        ) -> dict[str, Any]:
            e = self.ev("batch", b, "status", value, self.iso(d), "h8_world", note, tag=tag)
            self.turn(d, channel, source, template, [e], batch=b, **meta)
            return e

        status(day, "in_production", *self.via(["email", "tool"], [TOM, QMS]), "initial")
        day += rng.randint(3, 5)
        status(day, "qa_review", *self.via(["email", "minutes", "tool"], [TOM, LENA, QMS]))
        if profile == "hold":
            dev = f"DEV-{self.number('deviation'):05d}"
            self.entities[dev] = {"type": "deviation", "name": dev, "batch": b}
            day += rng.randint(2, 4)
            opened = [
                self.ev("deviation", dev, "batch", b, self.iso(day), "h8_world", "initial"),
                self.ev("deviation", dev, "status", "open", self.iso(day), "h8_world", "initial"),
            ]
            self.turn(
                day, *self.via(["email", "minutes"], [TOM, LENA]), "deviation_open", opened, deviation=dev, batch=b
            )
            hold_day = day + 1
            tag = f"{b}/wrong"
            wrong = status(hold_day, "on_hold", "email", LENA, "wrong", tag=tag)
            fix = hold_day + rng.randint(1, 3)
            retract = self.ev(
                "batch", b, "status", "on_hold", wrong["valid_from"], "synthetic", "retraction", "retract", retracts=tag
            )
            right = self.ev("batch", b, "status", "quarantined", wrong["valid_from"], "h8_world", "correction")
            self.turn(fix, *self.via(["email", "note"], [LENA, USER]), "batch_correction", [retract, right], batch=b)
            day = fix + rng.randint(4, 7)
            closed = [self.ev("deviation", dev, "status", "closed", self.iso(day), "h8_world", "update")]
            self.turn(
                day,
                *self.via(["email", "tool", "minutes"], [LENA, QMS, ROSA]),
                "deviation_close",
                closed,
                deviation=dev,
                batch=b,
            )
            day += rng.randint(1, 3)
            status(day, "qa_review", *self.via(["email", "tool"], [LENA, QMS]))
            if rng.random() < 0.5:
                day += rng.randint(3, 6)
                status(day, "released", *self.via(["email", "tool", "minutes"], [ROSA, QMS, USER]))
        elif profile == "oos":
            oos = f"OOS-{self.number('oos'):05d}"
            self.entities[oos] = {"type": "oos", "name": oos, "batch": b}
            day += rng.randint(2, 4)
            opened = [
                self.ev("oos", oos, "batch", b, self.iso(day), "h8_world", "initial"),
                self.ev("oos", oos, "status", "open", self.iso(day), "h8_world", "initial"),
            ]
            self.turn(day, *self.via(["email", "tool"], [PRIYA, KEN, QMS]), "oos_open", opened, oos=oos, batch=b)
            day += rng.randint(1, 2)
            status(day, "on_hold", *self.via(["email", "minutes"], [LENA, PRIYA]))
            day += rng.randint(3, 6)
            tag = f"{oos}/wrong"
            bad = self.ev("oos", oos, "status", "closed", self.iso(day), "synthetic", "wrong", tag=tag)
            self.turn(day, *self.via(["note", "minutes"], [USER, PRIYA]), "oos_close", [bad], oos=oos, batch=b)
            day += rng.randint(2, 4)
            retract = self.ev(
                "oos", oos, "status", "closed", bad["valid_from"], "synthetic", "retraction", "retract", retracts=tag
            )
            self.turn(day, "email", PRIYA, "oos_retraction", [retract], oos=oos, batch=b)
            day += rng.randint(4, 8)
            final = self.ev("oos", oos, "status", "closed", self.iso(day), "h8_world", "update")
            self.turn(day, *self.via(["email", "tool"], [PRIYA, QMS]), "oos_close", [final], oos=oos, batch=b)
            day += rng.randint(1, 2)
            if rng.random() < 0.5:
                status(day, "qa_review", *self.via(["email", "tool"], [LENA, QMS]))
            else:
                status(day, "rejected", *self.via(["email", "minutes"], [ROSA, LENA]))
        else:  # late
            dev = f"DEV-{self.number('deviation'):05d}"
            self.entities[dev] = {"type": "deviation", "name": dev, "batch": b}
            day += rng.randint(2, 5)
            valid = day
            heard = day + rng.randint(4, 7)
            opened = [
                self.ev("deviation", dev, "batch", b, self.iso(valid), "h8_world", "late"),
                self.ev("deviation", dev, "status", "open", self.iso(valid), "h8_world", "late"),
            ]
            self.turn(
                heard,
                *self.via(["email", "minutes", "note"], [ROSA, TOM, USER]),
                "deviation_late",
                opened,
                deviation=dev,
                batch=b,
            )
            day = heard + rng.randint(4, 8)
            closed = [self.ev("deviation", dev, "status", "closed", self.iso(day), "h8_world", "update")]
            self.turn(day, *self.via(["email", "tool"], [LENA, QMS]), "deviation_close", closed, deviation=dev, batch=b)
            if rng.random() < 0.6:
                day += rng.randint(2, 5)
                status(day, "released", *self.via(["email", "tool", "minutes"], [ROSA, QMS, USER]))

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
        values = rng.sample(range(low, low + 9999), 200)
        pools[kind] = values
    return pools


def build_scripts(world: Mapping[str, Any], seed: int = SEED) -> list[Script]:
    rng = random.Random(seed)
    labels = list(world["labels"])
    recalls = list(world["recalls"])
    orgs = list(world["organizations"])
    products = list(world["products"])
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
        b.label(labels.pop(), srng.randint(5, 12), correct=False)
        b.recall(terminated.pop(), srng.randint(1, 6), incremental=True, correct=False)
        second = ongoing.pop() if srng.random() < 0.4 and ongoing else terminated.pop()
        b.recall(second, srng.randint(6, 14), incremental=False, correct=not label_correct)
        b.organization(orgs.pop(), srng.randint(2, 10))
        chosen = srng.sample(products, 3)
        for product, profile in zip(chosen, srng.sample(["hold", "oos", "late"], 3), strict=True):
            b.batch(product, profile)
        scripts.append(b.build(srng.randint(0, 2**31)))
    return scripts


def scripts_json(scripts: Sequence[Script]) -> dict[str, Any]:
    return {"scripts": [s.as_dict() for s in scripts]}


def load_scripts(data: Mapping[str, Any]) -> list[Script]:
    return [Script.from_dict(s) for s in data["scripts"]]
