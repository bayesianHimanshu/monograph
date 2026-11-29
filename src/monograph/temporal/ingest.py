"""Getting facts into the log: the turn header as text states it, and C3-oracle's population from the gold stream.

Both arms write through the same path (`TemporalLog.write`). C3-oracle's facts are the stream's events for each
update turn, told by the turn's source on its channel; C3's come from extraction (`temporal/extract.py`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from monograph.sessions.generate import Session, Turn
from monograph.temporal.events import Script
from monograph.temporal.log import Fact, TemporalLog, Told

HEADER = re.compile(r"^## Turn (\d+) \| \w+ (\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}) \| (.+)$", re.MULTILINE)
CHANNELS = (
    ("email from ", "email"),
    ("note from ", "note"),
    ("tool output: ", "tool"),
    ("document excerpt shared by ", "document"),
    ("meeting minutes, recorded by ", "minutes"),
)


@dataclass(frozen=True, slots=True)
class Header:
    number: int
    what: str  # e.g. "email from Tom Becker (production) to Sam Okafor"
    channel: str
    sender: str  # the name after the channel words, without role or addressee


def header(turn: Turn) -> Header:
    m = HEADER.match(turn.text)
    if m is None:
        return Header(turn.number, "", "other", "")
    what = m.group(4).strip()
    for prefix, channel in CHANNELS:
        if what.startswith(prefix):
            sender = re.split(r" \(| to ", what[len(prefix) :])[0].strip()
            return Header(turn.number, what, channel, sender)
    return Header(turn.number, what, "other", what)


def populate_oracle(log: TemporalLog, script: Script, session: Session) -> int:
    """Write every update turn's events, in turn order; return the number of rows written."""
    events = {e.id: e for e in script.events}
    n = 0
    for t in session.turns:
        if t.update is None:
            continue
        ut = script.turns[t.update]
        facts = [
            Fact(
                e.entity_type,
                e.entity,
                e.attribute,
                e.value,
                date.fromisoformat(e.valid_from),
                e.kind,
                str(script.entities.get(e.entity, {}).get("name", "")),
            )
            for e in (events[i] for i in ut.events)
        ]
        n += len(log.write(facts, Told(t.number, t.at, ut.source.name, ut.channel)))
    return n
