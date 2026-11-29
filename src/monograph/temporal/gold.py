"""The gold: what the session has been told, as of a knowledge time, computed directly from the event stream.

This is the reference implementation, deliberately independent of the log's query code (`temporal/query.py`):
a few lines over the script's events, with no rows, closures or invalidation tables. A unit test checks that the
log, populated from the stream through its write path, answers every question as this module does.

Semantics, shared by both:

* known at T: the events whose turn arrived before T;
* an assertion is invalid at T if a retraction of it is known at T;
* the timeline of an attribute is its valid assertions ordered by `valid_from`; at one `valid_from`, the one
  recorded last wins;
* the value on date D is the last assertion of the timeline with `valid_from` <= D;
* the values after D are the timeline's values with `valid_from` > D, consecutive repeats merged, and without a
  leading repeat of the value on D;
* a batch can be released at T if its status today is qa_review and no deviation or OOS investigation whose
  batch is that batch is open today.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime

from monograph.temporal.events import Event, Script

ITEM_TYPES = ("deviation", "oos")


@dataclass
class Knowledge:
    """The script's events as known at one time. (Derived lists are cached on the instance; they are a function of
    the script and the time alone.)"""

    script: Script
    at: datetime
    _known: list[Event] | None = field(default=None, repr=False, compare=False)
    _gone: set[str] | None = field(default=None, repr=False, compare=False)
    _by_key: dict[tuple[str, str], list[Event]] | None = field(default=None, repr=False, compare=False)

    def known(self) -> list[Event]:
        if self._known is None:
            self._known = [e for e in self.script.events if self.script.recorded_at(e) < self.at]
        return self._known

    def retracted(self) -> set[str]:
        if self._gone is None:
            self._gone = {e.retracts for e in self.known() if e.kind == "retract" and e.retracts}
        return self._gone

    def _rows(self, entity: str, attribute: str) -> list[Event]:
        if self._by_key is None:
            self._by_key = {}
            for e in self.known():  # stream order is recording order
                self._by_key.setdefault((e.entity, e.attribute), []).append(e)
        return self._by_key.get((entity, attribute), [])

    def valid(self, entity: str, attribute: str) -> list[Event]:
        gone = self.retracted()
        rows = [(i, e) for i, e in enumerate(self._rows(entity, attribute)) if e.kind == "assert" and e.id not in gone]
        return [e for _, e in sorted(rows, key=lambda r: (r[1].valid_from, r[0]))]

    def invalidated(self, entity: str, attribute: str) -> list[Event]:
        gone = self.retracted()
        return [e for e in self._rows(entity, attribute) if e.id in gone]

    def timeline(self, entity: str, attribute: str) -> list[Event]:
        """One assertion per valid_from: the last recorded."""
        by_start: dict[str, Event] = {}
        for e in self.valid(entity, attribute):
            by_start[e.valid_from] = e
        return [by_start[k] for k in sorted(by_start)]

    def value_on(self, entity: str, attribute: str, day: date) -> Event | None:
        out = None
        for e in self.timeline(entity, attribute):
            if e.valid_date <= day:
                out = e
        return out

    def current(self, entity: str, attribute: str) -> Event | None:
        return self.value_on(entity, attribute, self.at.date())

    def values_after(self, entity: str, attribute: str, day: date) -> list[str]:
        before = self.value_on(entity, attribute, day)
        out: list[str] = []
        last = before.canonical if before else None
        for e in self.timeline(entity, attribute):
            if e.valid_date > day and e.canonical != last:
                out.append(e.canonical)
                last = e.canonical
        return out

    def held_values(self, entity: str, attribute: str) -> set[str]:
        """Every value the attribute held at some valid time, as known now."""
        return {e.canonical for e in self.timeline(entity, attribute)}

    def items_of(self, batch: str) -> list[str]:
        """Deviations and OOS investigations whose batch is this batch, as known now."""
        out = []
        for key, info in self.script.entities.items():
            if info["type"] not in ITEM_TYPES:
                continue
            link = self.current(key, "batch")
            if link is not None and link.canonical == batch:
                out.append(key)
        return sorted(out)

    def release(self, batch: str) -> tuple[bool, list[str]]:
        """(can release, blockers)."""
        blockers = []
        status = self.current(batch, "status")
        if status is None or status.canonical != "qa_review":
            blockers.append(f"status {status.canonical if status else 'unknown'}")
        for item in self.items_of(batch):
            s = self.current(item, "status")
            if s is not None and s.canonical == "open":
                blockers.append(f"{item} open")
        return not blockers, blockers

    def provenance(self, entity: str, attribute: str, value: str) -> list[Event]:
        """The valid assertions that told this value."""
        return [e for e in self.valid(entity, attribute) if e.canonical == value]


def decisions(script: Script, batch: str, times: Iterable[datetime]) -> set[bool]:
    return {Knowledge(script, t).release(batch)[0] for t in times}
