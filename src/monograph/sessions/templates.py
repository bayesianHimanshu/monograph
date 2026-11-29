"""Turn templates: hand-written phrasings of every fact kind on every channel, filler turns, and the turn header.

Nothing here is LLM-written. A turn's variant is chosen by a seeded generator, so a session renders the same way
every time. Facts keep their exact values and dates; only the wording varies. Batch statuses are written in words
in prose ("in QA review") and as codes in tool output (qa_review).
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


# ------------------------------------------------------------------------------------------- facts


def batch_status(c: Ctx) -> str:
    e: Event = c["events"][0]
    rng: random.Random = c["rng"]
    b, product, w = e.entity, c["script"].entities[e.entity]["product"], WORDS[e.value]
    same_day = e.valid_from == c["turn_date"]
    when = "today" if same_day and rng.random() < 0.5 else f"on {e.valid_from}"
    if c["channel"] == "tool":
        return (
            "QMS export: batch disposition\n"
            "batch_number | product | status | status_since\n"
            f"{b} | {product} | {e.value} | {e.valid_from}"
        )
    if c["channel"] == "minutes":
        return str(c["minutes"](f"Batch {b} ({product}) is {w} as of {e.valid_from}."))
    lines = [
        f"Subject: {b} status\n\nHi Sam, quick update: batch {b} ({product}) is {w} {when}.",
        f"Subject: {b}\n\nFYI, {b} of {product} moved to {w} {when}. Status code {e.value}.",
        f"Subject: disposition update\n\nBatch {b} ({product}): {w}, effective {e.valid_from}.",
    ]
    if c["channel"] == "note":
        return f"Note to self: {b} ({product}) is {w} {when}."
    return _v(rng, lines)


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
    sentence = _v(
        rng,
        [
            f"{noun} {key} was opened on {opened.valid_from} against batch {b}.",
            f"we opened {noun} {key} for batch {b} ({opened.valid_from}).",
            f"{noun} {key} is open on batch {b} since {opened.valid_from}.",
        ],
    )
    if c["channel"] == "minutes":
        return str(c["minutes"](sentence[0].upper() + sentence[1:]))
    if c["channel"] == "note":
        return f"Note to self: {sentence}"
    return f"Subject: {key} opened\n\nHi Sam, {sentence} I'll keep you posted."


def item_late(c: Ctx) -> str:
    link, opened = c["events"]
    rng: random.Random = c["rng"]
    noun = _item_noun(opened.entity_type)
    key, b = opened.entity, link.value
    sentence = _v(
        rng,
        [
            f"{noun} {key} on batch {b} was opened back on {opened.valid_from}; it never made it into the weekly"
            " list, so we are only hearing about it today. It is still open.",
            f"we just found out that {noun} {key} (batch {b}) has been open since {opened.valid_from}. The paperwork"
            " was stuck in the production office.",
        ],
    )
    if c["channel"] == "minutes":
        return str(c["minutes"](sentence[0].upper() + sentence[1:]))
    if c["channel"] == "note":
        return f"Note to self: {sentence}"
    return f"Subject: late notice, {key}\n\nSam, {sentence}"


def item_close(c: Ctx) -> str:
    e: Event = c["events"][0]
    rng: random.Random = c["rng"]
    noun = _item_noun(e.entity_type)
    b = c["script"].entities[e.entity]["batch"]
    if c["channel"] == "tool":
        table = "deviations" if e.entity_type == "deviation" else "OOS investigations"
        return f"QMS export: {table}\nid | batch | status | closed\n{e.entity} | {b} | closed | {e.valid_from}"
    sentence = _v(
        rng,
        [
            f"{noun} {e.entity} (batch {b}) was closed on {e.valid_from}.",
            f"{noun} {e.entity} is closed as of {e.valid_from}; the report is signed.",
        ],
    )
    if c["channel"] == "minutes":
        return str(c["minutes"](sentence[0].upper() + sentence[1:]))
    if c["channel"] == "note":
        return f"Note to self: {sentence}"
    return f"Subject: {e.entity} closed\n\nHi Sam, {sentence}"


def oos_retraction(c: Ctx) -> str:
    e: Event = c["events"][0]
    wrong = c["script"].event(e.retracts)
    told = c["script"].turns[wrong.turn]
    rng: random.Random = c["rng"]
    when = day_name(told.time)
    return _v(
        rng,
        [
            f"Subject: correction, {e.entity}\n\nSam, the note from {when} saying {e.entity} was closed was wrong."
            " The investigation is still open; the closure was for a different sample.",
            f"Subject: {e.entity} is NOT closed\n\nPlease disregard what was said on {when} about {e.entity} being"
            " closed. That was a mistake: it remains open.",
        ],
    )


def batch_correction(c: Ctx) -> str:
    retract, right = c["events"]
    wrong = c["script"].event(retract.retracts)
    told = c["script"].turns[wrong.turn]
    rng: random.Random = c["rng"]
    b = retract.entity
    text = _v(
        rng,
        [
            f"Correction to the update of {day_name(told.time)}: batch {b} was not put on hold on"
            f" {right.valid_from}. It was quarantined that day.",
            f"I got {b} wrong earlier ({day_name(told.time)}): on {right.valid_from} it went to quarantine, not on"
            " hold.",
        ],
    )
    if c["channel"] == "note":
        return f"Note to self: {text}"
    return f"Subject: correction, {b}\n\nSam, {text}"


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
        return str(c["minutes"](sentence[0].upper() + sentence[1:]))
    if c["channel"] == "note":
        return f"Note to self: {sentence}"
    return f"Subject: label update, {name}\n\nHi Sam, {sentence}"


def label_correction(c: Ctx) -> str:
    retract, right = c["events"]
    wrong = c["script"].event(retract.retracts)
    told = c["script"].turns[wrong.turn]
    sid = right.entity
    name = c["script"].entities[sid]["name"]
    version = c["turn"].meta["version"]
    return (
        f"Subject: correction, {name} label\n\nSam, in my message of {day_name(told.time)} I said version {version}"
        f" of the {name} label (set ID {sid}) lists {wrong.value} contraindications. That was wrong: it lists"
        f" {right.value}."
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
    sentence = _v(
        rng,
        [
            f"FDA classified recall {e.entity} as Class {e.value} on {e.valid_from}.",
            f"recall {e.entity} is Class {e.value} (center classification date {e.valid_from}).",
        ],
    )
    if c["channel"] == "minutes":
        return str(c["minutes"](sentence[0].upper() + sentence[1:]))
    return f"Subject: recall {e.entity}\n\nHi Sam, {sentence}"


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
    told = c["script"].turns[wrong.turn]
    return (
        f"Subject: correction, recall {right.entity}\n\nSam, I gave you the wrong class for recall {right.entity} on"
        f" {day_name(told.time)}: it is Class {right.value}, not Class {wrong.value} (classified {right.valid_from})."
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
        return str(c["minutes"](sentence[0].upper() + sentence[1:]))
    return f"Subject: supplier name change, labeler {e.entity}\n\nHi Sam, {sentence}"


BODIES: dict[str, Body] = {
    "batch_status": batch_status,
    "batch_correction": batch_correction,
    "deviation_open": item_open,
    "oos_open": item_open,
    "deviation_late": item_late,
    "deviation_close": item_close,
    "oos_close": item_close,
    "oos_retraction": oos_retraction,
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


def render_update(script: Script, turn: UpdateTurn, number: int, rng: random.Random) -> str:
    recorder = None
    ctx: Ctx = {
        "script": script,
        "turn": turn,
        "events": [script.event(e) for e in turn.events],
        "channel": turn.channel,
        "rng": rng,
        "turn_date": turn.time.date().isoformat(),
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
