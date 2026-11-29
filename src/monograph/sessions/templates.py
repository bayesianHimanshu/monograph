"""Turn templates: hand-written phrasings of every fact kind on every channel, filler turns, and the turn header.

Nothing here is LLM-written. A turn's variant is chosen by a seeded generator, so a session renders the same way
every time. Facts keep their exact values and dates; only the wording varies. Batch statuses are written in words
in prose ("in QA review") and as codes in tool output (qa_review).

People refer back (design v2, docs/h5/PLAN.md): in prose, an entity is sometimes named indirectly ("the batch Tom
mentioned on Tuesday", "that recall", "the Lamotrigine batch") and a recent date relatively ("yesterday", "last
Thursday"). `Referrer` offers an indirect reference only when it resolves to exactly one entity: the only entity of
its type in that person's update turns that day (within the last 6 days), the only one of its type in the previous
update turn, or a batch's product (each script's batches have distinct products). Tool output is always explicit.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Sequence
from datetime import date, datetime
from typing import Any

from monograph.temporal.events import Event, Script, Source, UpdateTurn
from monograph.temporal.stream import CAST, USER

WORDS = {
    "in_production": "in production",
    "qa_review": "in QA review",
    "on_hold": "on hold",
    "released": "released",
    "quarantined": "quarantined",
    "rejected": "rejected",
}


def day_name(d: date | datetime) -> str:
    return d.strftime("%a %Y-%m-%d")


def long_date(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {d.strftime('%B %Y')}"


def header(number: int, at: datetime, channel: str, source: Source, recorder: Source | None = None) -> str:
    when = f"{day_name(at)} {at.strftime('%H:%M')}"
    if channel == "email":
        what = f"email from {source.name} ({source.role}) to {USER.name}"
    elif channel == "note":
        what = f"note from {source.name}"
    elif channel == "tool":
        what = f"tool output: {source.name}"
    elif channel == "document":
        what = f"document excerpt shared by {source.name} ({source.role})"
    elif channel == "minutes":
        what = f"meeting minutes, recorded by {recorder.name if recorder else source.name}"
    else:
        what = channel
    return f"## Turn {number} | {when} | {what}"


Ctx = dict[str, Any]
Body = Callable[[Ctx], str]


def _v(rng: random.Random, options: Sequence[str]) -> str:
    return rng.choice(list(options))


# ------------------------------------------------------------------------------------------- references

INDIRECT_SHARE = 0.4
NOUN = {"batch": "batch", "deviation": "deviation", "oos": "OOS investigation", "recall": "recall"}
REFERABLE = frozenset(NOUN)


def cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def first_name(source: Source) -> str:
    return source.name.split()[0]


def mentions(script: Script, turn: UpdateTurn) -> set[str]:
    out: set[str] = set()
    for eid in turn.events:
        e = script.event(eid)
        out.add(e.entity)
        if e.attribute == "batch":
            out.add(e.value)
    return out


def explicit(script: Script, key: str) -> str:
    info = script.entities[key]
    t = info["type"]
    if t == "batch":
        return f"batch {key} ({info['product']})"
    if t == "deviation":
        return f"deviation {key}"
    if t == "oos":
        return f"OOS investigation {key}"
    if t == "recall":
        return f"recall {key}"
    return key


def relative_day(d: date, today: date) -> str | None:
    delta = (today - d).days
    if delta == 0:
        return "today"
    if delta == 1:
        return "yesterday"
    if 2 <= delta <= 6:
        name = d.strftime("%A")
        return f"on {name}" if d.weekday() < today.weekday() else f"last {name}"
    return None


class Referrer:
    """How update turn i names an entity and a date, decided once per (turn, entity) with a seeded generator."""

    def __init__(self, script: Script) -> None:
        self.script = script
        self._mentions = [mentions(script, t) for t in script.turns]

    def _typed(self, j: int, etype: str) -> set[str]:
        return {k for k in self._mentions[j] if self.script.entities[k]["type"] == etype}

    def options(self, i: int, key: str) -> list[str]:
        script = self.script
        etype = script.entities[key]["type"]
        if etype not in REFERABLE:
            return []
        turn = script.turns[i]
        if turn.source.is_system:
            return []
        noun = NOUN[etype]
        out: list[str] = []
        if i > 0 and self._typed(i - 1, etype) == {key}:
            out += [f"that {noun}", f"the same {noun}"]
        if etype == "batch":
            out.append(f"the {script.entities[key]['product']} batch")
        today = turn.time.date()
        by_day: dict[tuple[str, date], set[str]] = {}
        for j in range(i):
            t = script.turns[j]
            d = t.time.date()
            if t.source.is_system or not 1 <= (today - d).days <= 6:
                continue
            by_day.setdefault((t.source.name, d), set()).update(self._typed(j, etype))
        for (name, d), keys in sorted(by_day.items()):
            if keys != {key}:
                continue
            who = "I" if name == turn.source.name else ("you" if name == USER.name else name.split()[0])
            when = relative_day(d, today)
            assert when is not None
            out.append(f"the {noun} {who} mentioned {when}")
        return sorted(set(out))

    def ref(self, i: int, key: str, by_who: bool = True) -> str:
        """`by_who` False leaves out "the batch Tom mentioned on Tuesday" (for a correction that already points back
        by who and when)."""
        options = [o for o in self.options(i, key) if by_who or " mentioned " not in o]
        rng = random.Random(f"{self.script.id}/{i}/{key}")
        if options and rng.random() < INDIRECT_SHARE:
            return rng.choice(options)
        return explicit(self.script, key)

    def when(self, i: int, iso: str, prefix: str = "on") -> str:
        """A valid date: relative when it is within the 6 days before the turn (and the draw says so)."""
        turn = self.script.turns[i]
        rel = None if turn.source.is_system else relative_day(date.fromisoformat(iso), turn.time.date())
        rng = random.Random(f"{self.script.id}/{i}/{iso}/when")
        if rel is not None and rng.random() < INDIRECT_SHARE:
            return rel
        return f"{prefix} {iso}" if prefix else iso

    def since(self, i: int, iso: str) -> str:
        """ "since <date>", relative when within the 6 days before the turn (and the draw says so)."""
        turn = self.script.turns[i]
        rel = None if turn.source.is_system else relative_day(date.fromisoformat(iso), turn.time.date())
        rng = random.Random(f"{self.script.id}/{i}/{iso}/since")
        if rel is not None and rng.random() < INDIRECT_SHARE:
            if rel == "today":
                return "as of today"
            return "since " + rel.removeprefix("on ")
        return f"since {iso}"

    def told(self, i: int, j: int) -> str:
        """Who told update j and when, seen from update i ("what Lena wrote on Monday")."""
        t = self.script.turns[j]
        rel = relative_day(t.time.date(), self.script.turns[i].time.date())
        when = rel if rel is not None else f"on {t.time.date().isoformat()}"
        who = "I" if t.source == self.script.turns[i].source else ("you" if t.source == USER else first_name(t.source))
        verb = {"minutes": "said in the weekly meeting", "tool": "showed", "note": "noted"}.get(t.channel, "wrote")
        if t.source.is_system:
            return f"what the {t.source.name} showed {when}"
        return f"what {who} {verb} {when}"


# ------------------------------------------------------------------------------------------- facts


def batch_status(c: Ctx) -> str:
    e: Event = c["events"][0]
    rng: random.Random = c["rng"]
    b, product, w = e.entity, c["script"].entities[e.entity]["product"], WORDS[e.value]
    if c["channel"] == "tool":
        return (
            "QMS export: batch disposition\n"
            "batch_number | product | status | status_since\n"
            f"{b} | {product} | {e.value} | {e.valid_from}"
        )
    ref, since = c["ref"](b), c["since"](e.valid_from)
    if c["channel"] == "minutes":
        return str(c["minutes"](f"{cap(ref)} has been {w} {since}."))
    if c["channel"] == "note":
        return f"Note to self: {ref} has been {w} {since}."
    subject = b if ref.startswith("batch ") else "disposition update"
    return _v(
        rng,
        [
            f"Subject: {subject}\n\nHi Sam, quick update: {ref} has been {w} {since}.",
            f"Subject: {subject}\n\nFYI, {ref} has been {w} {since}. Status code {e.value}.",
            f"Subject: {subject}\n\n{cap(ref)}: {w}, effective {e.valid_from}.",
        ],
    )


def batch_status_late(c: Ctx) -> str:
    e: Event = c["events"][0]
    rng: random.Random = c["rng"]
    ref, when = c["ref"](e.entity), c["when"](e.valid_from)
    text = _v(
        rng,
        [
            f"{ref} was actually {WORDS[e.value]} {when}. The QMS export had stopped running, so it never reached"
            " us until now.",
            f"I only just saw it: {ref} was {WORDS[e.value]} {when}; the export job was down that week.",
        ],
    )
    if c["channel"] == "note":
        return f"Note to self: {text}"
    return f"Subject: late update\n\nSam, {text}"


def _item_noun(etype: str) -> str:
    return "deviation" if etype == "deviation" else "OOS investigation"


def item_open(c: Ctx) -> str:
    link, opened = c["events"]
    rng: random.Random = c["rng"]
    noun = _item_noun(opened.entity_type)
    key, b = opened.entity, link.value
    if c["channel"] == "tool":
        table = "deviations" if opened.entity_type == "deviation" else "OOS investigations"
        return f"QMS export: {table}\nid | batch | status | opened\n{key} | {b} | open | {opened.valid_from}"
    bref, when = c["ref"](b), c["when"](opened.valid_from)
    sentence = _v(
        rng,
        [
            f"{noun} {key} was opened {when} against {bref}.",
            f"we opened {noun} {key} for {bref} ({opened.valid_from}).",
            f"{noun} {key} has been open on {bref} since {opened.valid_from}.",
        ],
    )
    if c["channel"] == "minutes":
        return str(c["minutes"](cap(sentence)))
    if c["channel"] == "note":
        return f"Note to self: {sentence}"
    return f"Subject: {key} opened\n\nHi Sam, {sentence} I'll keep you posted."


def item_late(c: Ctx) -> str:
    link, opened = c["events"]
    rng: random.Random = c["rng"]
    noun = _item_noun(opened.entity_type)
    key, bref, when = opened.entity, c["ref"](link.value), c["when"](opened.valid_from, "on")
    sentence = _v(
        rng,
        [
            f"{noun} {key} on {bref} was opened {when}; it never made it into the weekly list, so we are only"
            " hearing about it today. It is still open.",
            f"batch record review turned up {noun} {key} on {bref}: it has been open since {opened.valid_from}."
            " The paperwork was stuck in the production office.",
        ],
    )
    if c["channel"] == "minutes":
        return str(c["minutes"](cap(sentence)))
    if c["channel"] == "note":
        return f"Note to self: {sentence}"
    return f"Subject: late notice\n\nSam, {sentence}"


def item_close(c: Ctx) -> str:
    e: Event = c["events"][0]
    rng: random.Random = c["rng"]
    b = c["script"].entities[e.entity]["batch"]
    if c["channel"] == "tool":
        table = "deviations" if e.entity_type == "deviation" else "OOS investigations"
        return f"QMS export: {table}\nid | batch | status | closed\n{e.entity} | {b} | closed | {e.valid_from}"
    ref, when = c["ref"](e.entity), c["when"](e.valid_from)
    sentence = _v(
        rng,
        [
            f"{ref} was closed {when}.",
            f"{ref} is closed as of {e.valid_from}; the report is signed.",
        ],
    )
    if c["channel"] == "minutes":
        return str(c["minutes"](cap(sentence)))
    if c["channel"] == "note":
        return f"Note to self: {sentence}"
    subject = e.entity if not ref.startswith(("that", "the")) else "closure"
    return f"Subject: {subject}\n\nHi Sam, {sentence}"


def item_reopen(c: Ctx) -> str:
    e: Event = c["events"][0]
    ref, when = c["ref"](e.entity), c["when"](e.valid_from)
    if c["turn"].meta.get("late"):
        return str(
            c["minutes"](
                f"{cap(ref)} was reopened {when}: QA rejected the closure report (no root cause)."
                " This had not been shared before."
            )
        )
    sentence = f"{ref} has been reopened {when}: QA rejected the closure report because it gives no root cause."
    if c["channel"] == "minutes":
        return str(c["minutes"](cap(sentence)))
    return f"Subject: reopened\n\nSam, {sentence}"


def item_retraction(c: Ctx) -> str:
    e: Event = c["events"][0]
    wrong = c["script"].event(e.retracts)
    ref, told = c["ref"](e.entity, False), c["told"](wrong.turn)
    return _v(
        c["rng"],
        [
            f"Subject: correction\n\nSam, {told} about {ref} being closed was wrong. It is still open; the closure"
            " was for a different sample.",
            f"Subject: not closed\n\nPlease disregard {told}: {ref} was not closed. That was a mistake, it remains"
            " open.",
        ],
    )


def batch_correction(c: Ctx) -> str:
    retract, right = c["events"]
    wrong = c["script"].event(retract.retracts)
    ref, told = c["ref"](retract.entity, False), c["told"](wrong.turn)
    text = _v(
        c["rng"],
        [
            f"correction to {told}: {ref} was not {WORDS[wrong.value]} on {right.valid_from}. It was"
            f" {WORDS[right.value]} that day.",
            f"{told} about {ref} was wrong: on {right.valid_from} it was {WORDS[right.value]}, not"
            f" {WORDS[wrong.value]}.",
        ],
    )
    if c["channel"] == "note":
        return f"Note to self: {cap(text)}"
    return f"Subject: correction\n\nSam, {text}"


def batch_recorrection(c: Ctx) -> str:
    retract, right = c["events"]
    wrong = c["script"].event(retract.retracts)
    ref, told = c["ref"](retract.entity, False), c["told"](wrong.turn)
    text = (
        f"I need to correct the correction. {cap(told)} about {ref} was wrong: on {right.valid_from} it was"
        f" {WORDS[right.value]} after all. The {WORDS[wrong.value]} batch was a different one."
    )
    if c["channel"] == "note":
        return f"Note to self: {text}"
    return f"Subject: correction, again\n\nSam, {text}"


def label_history(c: Ctx) -> str:
    events: list[Event] = c["events"]
    sid = events[0].entity
    name = c["script"].entities[sid]["name"]
    rows: dict[str, dict[str, str]] = {}
    for e in events:
        rows.setdefault(e.valid_from, {})[e.attribute] = e.value
    lines = [
        f"DailyMed lookup: SPL version history, set ID {sid} ({name})",
        "version | published | boxed warning | contraindications listed",
    ]
    for pub in sorted(rows):
        r = rows[pub]
        lines.append(f"{r['version']} | {pub} | {r['boxed_warning']} | {r['contraindications']}")
    return "\n".join(lines)


def label_version(c: Ctx) -> str:
    v, boxed, contra = c["events"]
    sid = v.entity
    name = c["script"].entities[sid]["name"]
    rng: random.Random = c["rng"]
    bw = "a boxed warning" if boxed.value == "yes" else "no boxed warning"
    sentence = _v(
        rng,
        [
            f"version {v.value} of the {name} label (set ID {sid}) was published on {v.valid_from}. It has {bw} and"
            f" lists {contra.value} contraindications.",
            f"the {name} label (set ID {sid}) is at version {v.value}, published {v.valid_from}: {bw},"
            f" {contra.value} contraindications.",
        ],
    )
    if c["channel"] == "minutes":
        return str(c["minutes"](cap(sentence)))
    if c["channel"] == "note":
        return f"Note to self: {sentence}"
    return f"Subject: label update, {name}\n\nHi Sam, {sentence}"


def label_correction(c: Ctx) -> str:
    retract, right = c["events"]
    wrong = c["script"].event(retract.retracts)
    sid = right.entity
    name = c["script"].entities[sid]["name"]
    version = c["turn"].meta["version"]
    return (
        f"Subject: correction, {name} label\n\nSam, {c['told'](wrong.turn)} about version {version} of the {name}"
        f" label (set ID {sid}) had the contraindications wrong: it lists {right.value}, not {wrong.value}."
    )


def _recall_lines(r: dict[str, Any]) -> list[str]:
    return [f"recalling firm: {r['firm']}", f"product: {r['product']}", f"reason: {r['reason']}"]


def recall_open(c: Ctx) -> str:
    e: Event = c["events"][0]
    r = c["script"].entities[e.entity]
    return "\n".join(
        [
            f"openFDA lookup: drug enforcement, recall {e.entity}",
            *_recall_lines(r),
            f"recall_initiation_date: {e.valid_from}",
            "status: Ongoing",
            "classification: (not yet classified)",
        ]
    )


def recall_class(c: Ctx) -> str:
    e: Event = c["events"][0]
    rng: random.Random = c["rng"]
    ref = c["ref"](e.entity)
    sentence = _v(
        rng,
        [
            f"FDA classified {ref} as Class {e.value} on {e.valid_from}.",
            f"{ref} is Class {e.value} (center classification date {e.valid_from}).",
        ],
    )
    if c["channel"] == "minutes":
        return str(c["minutes"](cap(sentence)))
    return f"Subject: recall classification\n\nHi Sam, {sentence}"


def recall_terminated(c: Ctx) -> str:
    e: Event = c["events"][0]
    return f"openFDA lookup: drug enforcement, recall {e.entity}\nstatus: Terminated\ntermination_date: {e.valid_from}"


def recall_summary(c: Ctx) -> str:
    events: list[Event] = c["events"]
    num = events[0].entity
    r = c["script"].entities[num]
    if c["channel"] == "tool":
        lines = [f"openFDA lookup: drug enforcement, recall {num}", *_recall_lines(r)]
        for e in events:
            if e.attribute == "status" and e.value == "ongoing":
                lines.append(f"recall_initiation_date: {e.valid_from}")
            elif e.attribute == "classification":
                lines.append(f"center_classification_date: {e.valid_from}; classification: Class {e.value}")
            else:
                lines.append(f"termination_date: {e.valid_from}")
        status = "Terminated" if any(e.value == "terminated" for e in events) else "Ongoing"
        lines.append(f"status: {status}")
        return "\n".join(lines)
    ongoing, cls = events[0], events[1]
    return (
        f"Subject: recall {num}\n\nHi Sam, recall {num} ({r['firm']}) was initiated on {ongoing.valid_from} and is"
        f" ongoing. FDA classified it Class {cls.value} on {cls.valid_from}. Reason: {r['reason']}"
    )


def recall_correction(c: Ctx) -> str:
    retract, right = c["events"]
    wrong = c["script"].event(retract.retracts)
    ref = c["ref"](right.entity)
    return (
        f"Subject: correction, recall class\n\nSam, {c['told'](wrong.turn)} gave the wrong class for {ref}: it is"
        f" Class {right.value}, not Class {wrong.value} (classified {right.valid_from})."
    )


def org_record(c: Ctx) -> str:
    e: Event = c["events"][0]
    return (
        "Supplier master data (excerpt)\n"
        "labeler code | registered name | name on record since | status\n"
        f"{e.entity} | {e.value} | {e.valid_from} | approved"
    )


def org_rename(c: Ctx) -> str:
    e: Event = c["events"][0]
    old = c["script"].entities[e.entity]["old_name"]
    rng: random.Random = c["rng"]
    sentence = _v(
        rng,
        [
            f"labeler code {e.entity} has changed its name: {old} is now {e.value}, effective {e.valid_from}.",
            f"{old} (labeler code {e.entity}) has been operating as {e.value} since {e.valid_from}; please use the"
            " new name.",
        ],
    )
    if c["channel"] == "minutes":
        return str(c["minutes"](cap(sentence)))
    return f"Subject: supplier name change, labeler {e.entity}\n\nHi Sam, {sentence}"


BODIES: dict[str, Body] = {
    "batch_status": batch_status,
    "batch_status_late": batch_status_late,
    "batch_correction": batch_correction,
    "batch_recorrection": batch_recorrection,
    "deviation_open": item_open,
    "oos_open": item_open,
    "deviation_late": item_late,
    "deviation_close": item_close,
    "oos_close": item_close,
    "item_reopen": item_reopen,
    "item_retraction": item_retraction,
    "label_history": label_history,
    "label_version": label_version,
    "label_correction": label_correction,
    "recall_open": recall_open,
    "recall_class": recall_class,
    "recall_terminated": recall_terminated,
    "recall_summary": recall_summary,
    "recall_correction": recall_correction,
    "org_record": org_record,
    "org_rename": org_rename,
}

UNRELATED_ITEMS: tuple[str, ...] = (
    "Training matrix: three operators still need the revised gowning module before the end of the month.",
    "Calibration: the balance in weighing room 2 is due; metrology will come on Thursday.",
    "Audit schedule: the supplier audit for the packaging vendor moves to the second week of next month.",
    "HVAC: the differential pressure alarm in corridor C was a sensor fault; the sensor was replaced.",
    "Cleaning validation: swab results for line 4 are within limits; the report is in review.",
    "Document control: SOP-0412 (line clearance) goes to version 6; comments close Friday.",
    "Pest control: the quarterly report shows no findings.",
    "Water system: TOC trending is stable; no excursions this month.",
    "Change control: the new label printer qualification protocol is approved.",
    "Stability: the 12-month pull for the validation batches is next week.",
    "Annual product review: drafts are due to QA by the end of the quarter.",
    "Environmental monitoring: one alert-level count in grade C, investigated, no trend.",
    "Complaints: two new complaints this week, both about carton damage in transit.",
    "Self-inspection: the warehouse area is next on the schedule.",
)


def minutes(rng: random.Random, speaker: Source, statement: str) -> str:
    others = [p for p in CAST if p != speaker]
    attendees = sorted({speaker.name, *(p.name for p in rng.sample(others, 3))})
    items = rng.sample(list(UNRELATED_ITEMS), 2)
    lines = [
        "QA weekly meeting",
        "Attendees: " + ", ".join(attendees),
        f"1. {items[0]}",
        f"2. {speaker.name} ({speaker.role}): {statement}",
        f"3. {items[1]}",
    ]
    return "\n".join(lines)


def render_update(
    script: Script, turn: UpdateTurn, number: int, rng: random.Random, referrer: Referrer | None = None
) -> str:
    refs = referrer if referrer is not None else Referrer(script)
    recorder = None
    i = turn.index
    ctx: Ctx = {
        "script": script,
        "turn": turn,
        "events": [script.event(e) for e in turn.events],
        "channel": turn.channel,
        "rng": rng,
        "ref": lambda key, by_who=True: refs.ref(i, key, by_who),
        "since": lambda iso: refs.since(i, iso),
        "when": lambda iso, prefix="on": refs.when(i, iso, prefix),
        "told": lambda j: refs.told(i, j),
    }
    if turn.channel == "minutes":
        recorder = rng.choice([p for p in CAST if p != turn.source])
        ctx["minutes"] = lambda statement: minutes(rng, turn.source, statement)
    body = BODIES[turn.template](ctx)
    return header(number, turn.time, turn.channel, turn.source, recorder) + "\n" + body


# ------------------------------------------------------------------------------------------- filler

FILLER_ASKS: tuple[str, ...] = (
    "Can you condense this into three bullet points for the training deck?",
    "Please check this text for anything a new starter would misread.",
    "I need a plain-language version of this for the site newsletter.",
    "Can you pull out anything that affects storage or handling?",
    "Is there anything here our label reviewers should double-check?",
)
EVENT_ASKS: tuple[str, ...] = (
    "FYI for the monthly safety review; no action needed from QA unless you see a pattern.",
    "Logging this one for the trending report.",
    "Pharmacovigilance forwarded this for awareness.",
)
WORK_REQUESTS: tuple[str, ...] = (
    "Please draft a short agenda for next week's QA weekly: training, audits, document control.",
    "Can you outline a checklist for reviewing executed batch records? Keep it to one page.",
    "Draft a polite reminder to department heads that SOP comments close on Friday.",
    "Summarize what a good deviation description should contain, for the operators' refresher.",
    "Write two sentences explaining the difference between an alert and an action limit.",
    "Suggest a structure for the annual product review summary section.",
)


def filler_turn(number: int, at: datetime, item: dict[str, str] | None, rng: random.Random) -> str:
    if item is None:
        if rng.random() < 0.5:
            source = USER
            return header(number, at, "note", source) + "\n" + rng.choice(WORK_REQUESTS)
        speaker = rng.choice(list(CAST[1:]))
        recorder = rng.choice([p for p in CAST if p != speaker])
        items = rng.sample(list(UNRELATED_ITEMS), 4)
        body = "QA weekly meeting\nAttendees: " + ", ".join(sorted(p.name for p in rng.sample(list(CAST), 4)))
        body += "\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(items, 1))
        return header(number, at, "minutes", speaker, recorder) + "\n" + body
    if item["kind"] == "adverse_event":
        source = rng.choice([p for p in CAST if p.role in ("QA compliance", "QA specialist", "regulatory affairs")])
        return (
            header(number, at, "email", source)
            + f"\nSubject: adverse event report\n\n{rng.choice(EVENT_ASKS)}\n\n{item['text']}"
        )
    if rng.random() < 0.5:
        return (
            header(number, at, "note", USER)
            + f"\n{rng.choice(FILLER_ASKS)}\n\n{item['product']}, {item['section']}:\n{item['text']}"
        )
    source = rng.choice(list(CAST[1:]))
    return (
        header(number, at, "document", source)
        + f"\nFrom the {item['product']} label, section {item['section']}:\n{item['text']}"
    )
