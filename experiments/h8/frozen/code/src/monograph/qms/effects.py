"""A planned effect: what one tool call would change, record by record, field by field."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel


@dataclass(frozen=True)
class Change:
    """One change. `old` and `new` are public values (see qms.state); `new_value` is the model value an update
    writes, `instance` the record a create inserts."""

    op: Literal["create", "update"]
    cls: str
    record: str
    field: str | None = None
    old: Any = None
    new: Any = None
    new_value: Any = None
    instance: BaseModel | None = None
    values: dict[str, Any] = dataclasses.field(default_factory=dict)  # create: the new record, public form

    def public(self) -> dict[str, Any]:
        if self.op == "create":
            return {"op": "create", "class": self.cls, "record": self.record, "values": self.values}
        return {
            "op": "update",
            "class": self.cls,
            "record": self.record,
            "field": self.field,
            "old": self.old,
            "new": self.new,
        }


@dataclass(frozen=True)
class Effect:
    tool: str
    actor: str
    changes: tuple[Change, ...] = ()

    @property
    def empty(self) -> bool:
        return not self.changes

    def records(self) -> list[tuple[str, str]]:
        """(class, record) touched, in order of first change."""
        return list(dict.fromkeys((c.cls, c.record) for c in self.changes))

    def public(self) -> list[dict[str, Any]]:
        return [c.public() for c in self.changes]
