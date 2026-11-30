"""What the log says as known at one time: the query semantics, one pure-Python module over the log's rows, used by
both stores (`temporal/log.py`). H5's gold (`temporal/gold.py`) is an independent reference implementation of the
same semantics over the event stream; tests check the two agree on every question.

At knowledge time T, only rows recorded before T exist. An assertion is valid at T if no invalidation of it is
known at T. Its interval is [`valid_from`, `valid_to`), where `valid_to` is the latest closure of it known at T
(none: open). The value on a date is the valid assertion whose interval contains the date.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from monograph.temporal.log import AssertionRow, InvalidationRow, Rows


@dataclass
class View:
    rows: Rows
    at: datetime
    _known: list[AssertionRow] | None = field(default=None, repr=False)
    _gone: dict[int, InvalidationRow] | None = field(default=None, repr=False)
    _valid_to: dict[int, date | None] | None = field(default=None, repr=False)

    def known(self) -> list[AssertionRow]:
        if self._known is None:
            self._known = [a for a in self.rows.assertions if a.recorded_at < self.at]
        return self._known

    def gone(self) -> dict[int, InvalidationRow]:
        """Invalidated assertion ID -> its invalidation, as known now."""
        if self._gone is None:
            invs = [i for i in self.rows.invalidations if i.recorded_at < self.at]
            self._gone = {i.assertion: i for i in invs}  # an invalidation takes back one assertion, by its ID
        return self._gone

    def valid_to(self, a: AssertionRow) -> date | None:
        if self._valid_to is None:
            self._valid_to = {}
            for c in self.rows.closures:
                if c.recorded_at < self.at:
                    self._valid_to[c.assertion] = c.valid_to
        return self._valid_to.get(a.id)

    def valid(self, entity: str, attribute: str) -> list[AssertionRow]:
        gone = self.gone()
        return [
            a
            for a in self.known()
            if a.kind == "assert" and a.entity == entity and a.attribute == attribute and a.id not in gone
        ]

    def holds_on(self, a: AssertionRow, day: date) -> bool:
        end = self.valid_to(a)
        return a.valid_from <= day and (end is None or day < end)

    def timeline(self, entity: str, attribute: str) -> list[AssertionRow]:
        """The valid assertions with a non-empty interval, by `valid_from`."""
        rows = [a for a in self.valid(entity, attribute) if (e := self.valid_to(a)) is None or e > a.valid_from]
        return sorted(rows, key=lambda a: (a.valid_from, a.id))

    def value_on(self, entity: str, attribute: str, day: date) -> AssertionRow | None:
        out = None
        for a in self.timeline(entity, attribute):
            if self.holds_on(a, day):
                out = a
        return out

    def current(self, entity: str, attribute: str) -> AssertionRow | None:
        return self.value_on(entity, attribute, self.at.date())

    def values_after(self, entity: str, attribute: str, day: date) -> list[AssertionRow]:
        """The assertions that became valid after `day`, consecutive repeats merged, without a leading repeat of the
        value on `day`."""
        before = self.value_on(entity, attribute, day)
        last = before.canonical if before else None
        out: list[AssertionRow] = []
        for a in self.timeline(entity, attribute):
            if a.valid_from > day and a.canonical != last:
                out.append(a)
                last = a.canonical
        return out

    def invalidated(self, entity: str, attribute: str) -> list[tuple[AssertionRow, AssertionRow]]:
        """(assertion taken back, the retraction that took it back)."""
        by_id = {a.id: a for a in self.known()}
        out = []
        for a in self.known():
            if a.entity == entity and a.attribute == attribute and a.id in self.gone():
                out.append((a, by_id[self.gone()[a.id].invalidated_by]))
        return out

    def entities(self, entity_type: str | None = None) -> list[str]:
        seen: dict[str, None] = {}
        for a in self.known():
            if entity_type is None or a.entity_type == entity_type:
                seen.setdefault(a.entity, None)
        return list(seen)

    def attributes(self, entity: str) -> list[str]:
        seen: dict[str, None] = {}
        for a in self.known():
            if a.entity == entity and a.kind == "assert":
                seen.setdefault(a.attribute, None)
        return list(seen)

    def where(self, entity_type: str, attribute: str, value: str) -> list[str]:
        """The entities of a type whose value of the attribute today is `value` (canonical)."""
        out = []
        for e in self.entities(entity_type):
            now = self.current(e, attribute)
            if now is not None and now.canonical == value:
                out.append(e)
        return sorted(out)

    def provenance(self, entity: str, attribute: str, value: str | None = None) -> list[AssertionRow]:
        return [a for a in self.valid(entity, attribute) if value is None or a.canonical == value]

    def release(self, batch: str) -> tuple[bool, list[str]]:
        """H5's release rule over the log: status qa_review today and no open deviation or OOS on the batch."""
        blockers = []
        status = self.current(batch, "status")
        if status is None or status.canonical != "qa_review":
            blockers.append(f"status {status.canonical if status else 'unknown'}")
        for item in self.where("deviation", "batch", batch) + self.where("oos", "batch", batch):
            s = self.current(item, "status")
            if s is not None and s.canonical == "open":
                blockers.append(f"{item} open")
        return not blockers, blockers
