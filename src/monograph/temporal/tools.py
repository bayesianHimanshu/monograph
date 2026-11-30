"""C3's tools over the log: `current`, `as_of`, `history`, `changes_since` and `provenance` (docs/h5_1/PLAN.md, "The
tools"). Every call sees the log as known when the question is asked; nothing recorded later is visible.

The typed methods return plain data (what tests compare with the gold); `execute` serializes them for the agent.
The definitions are hand-written and the same for C3 and C3-oracle.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import date, datetime
from typing import Any

from monograph.temporal.events import ATTRIBUTES, ENTITY_TYPES, Script, canonical, entity_type_of
from monograph.temporal.log import AssertionRow, Rows
from monograph.temporal.query import View
from monograph.tools.registry import ToolError

_ENTITY = {"type": "string", "description": "The entity's key, e.g. B-42774, DEV-10234, D-1234-2021, or a set ID."}
_ATTRIBUTE = {
    "type": "string",
    "description": "label: version, boxed_warning, contraindications; recall: status, classification; "
    "organization: name; batch: status; deviation and oos: status, batch.",
}
_DATE = {"type": "string", "pattern": r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$", "description": "YYYY-MM-DD"}

DEFINITIONS: tuple[dict[str, Any], ...] = (
    {
        "name": "current",
        "description": "What the log says is true today. Give `entity` (and optionally `attribute`) for that "
        "entity's current values; or give `entity_type`, `attribute` and `value` (and no entity) for the entities "
        "of that type whose value today is that value, e.g. the deviations whose batch is B-42774.",
        "input_schema": {
            "type": "object",
            "properties": {
                "entity": _ENTITY,
                "attribute": _ATTRIBUTE,
                "entity_type": {"type": "string", "enum": list(ENTITY_TYPES)},
                "value": {"type": "string"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "as_of",
        "description": "The value an attribute had on a date (valid time), as known now.",
        "input_schema": {
            "type": "object",
            "properties": {"entity": _ENTITY, "attribute": _ATTRIBUTE, "date": _DATE},
            "required": ["entity", "attribute", "date"],
            "additionalProperties": False,
        },
    },
    {
        "name": "history",
        "description": "An attribute's whole timeline as known now, oldest first, with each value's valid interval, "
        "and the statements that were taken back (with the correction that took them back).",
        "input_schema": {
            "type": "object",
            "properties": {"entity": _ENTITY, "attribute": _ATTRIBUTE},
            "required": ["entity", "attribute"],
            "additionalProperties": False,
        },
    },
    {
        "name": "changes_since",
        "description": "The values an attribute changed to after a date, in order (one per change).",
        "input_schema": {
            "type": "object",
            "properties": {"entity": _ENTITY, "attribute": _ATTRIBUTE, "date": _DATE},
            "required": ["entity", "attribute", "date"],
            "additionalProperties": False,
        },
    },
    {
        "name": "provenance",
        "description": "Who told us an attribute's values (or one value), on which channel, and when we learned "
        "it. Only statements still valid are listed.",
        "input_schema": {
            "type": "object",
            "properties": {"entity": _ENTITY, "attribute": _ATTRIBUTE, "value": {"type": "string"}},
            "required": ["entity", "attribute"],
            "additionalProperties": False,
        },
    },
)


def _row(v: View, a: AssertionRow) -> dict[str, Any]:
    end = v.valid_to(a)
    return {
        "assertion": a.id,
        "attribute": a.attribute,
        "value": a.value,
        "valid_from": a.valid_from.isoformat(),
        "valid_to": end.isoformat() if end else None,
        "told_by": a.source,
        "channel": a.channel,
        "learned_on": a.recorded_at.date().isoformat(),
    }


class LogTools:
    """The tools for one question: the log's rows (read when the question is asked) and the question's time."""

    def __init__(self, rows: Callable[[], Rows], at: datetime) -> None:
        self._rows = rows
        self.at = at

    def _view(self, at: datetime) -> View:
        return View(self._rows(), at)

    def _check(self, v: View, entity: str, attribute: str | None) -> None:
        if entity not in v.entities():
            near = [e for e in v.entities() if entity.lower() in e.lower() or e.lower() in entity.lower()][:5]
            raise ToolError(f"no entity {entity!r} in the log" + (f"; did you mean {near}?" if near else ""))
        etype: str = entity_type_of(entity) or next(a.entity_type for a in v.known() if a.entity == entity)
        if attribute is not None and attribute not in ATTRIBUTES.get(etype, {}):
            raise ToolError(f"{etype} has no attribute {attribute!r}; it has {sorted(ATTRIBUTES.get(etype, {}))}")

    def current(
        self,
        entity: str | None = None,
        attribute: str | None = None,
        entity_type: str | None = None,
        value: str | None = None,
    ) -> dict[str, Any]:
        v = self._view(self.at)
        if entity is None:
            if not (entity_type and attribute and value):
                raise ToolError("give either entity, or entity_type, attribute and value")
            c = canonical(entity_type, attribute, value)
            if c is None:
                raise ToolError(f"{value!r} is not a value of {entity_type}.{attribute}")
            return {
                "entity_type": entity_type,
                "attribute": attribute,
                "value": c,
                "entities": v.where(entity_type, attribute, c),
            }
        self._check(v, entity, attribute)
        attrs = [attribute] if attribute else v.attributes(entity)
        values = [_row(v, a) for at in attrs if (a := v.current(entity, at)) is not None]
        return {"entity": entity, "today": self.at.date().isoformat(), "values": values}

    def as_of(self, entity: str, attribute: str, date_: str) -> dict[str, Any]:
        v = self._view(self.at)  # as known when asked: nothing recorded later
        self._check(v, entity, attribute)
        a = v.value_on(entity, attribute, date.fromisoformat(date_))
        return {"entity": entity, "attribute": attribute, "date": date_, "value": _row(v, a) if a else None}

    def history(self, entity: str, attribute: str) -> dict[str, Any]:
        v = self._view(self.at)
        self._check(v, entity, attribute)
        return {
            "entity": entity,
            "attribute": attribute,
            "timeline": [_row(v, a) for a in v.timeline(entity, attribute)],
            "taken_back": [
                {
                    "value": a.value,
                    "valid_from": a.valid_from.isoformat(),
                    "told_by": a.source,
                    "learned_on": a.recorded_at.date().isoformat(),
                    "taken_back_by": r.source,
                    "taken_back_on": r.recorded_at.date().isoformat(),
                }
                for a, r in v.invalidated(entity, attribute)
            ],
        }

    def changes_since(self, entity: str, attribute: str, date_: str) -> dict[str, Any]:
        v = self._view(self.at)
        self._check(v, entity, attribute)
        rows = v.values_after(entity, attribute, date.fromisoformat(date_))
        return {"entity": entity, "attribute": attribute, "since": date_, "changes": [_row(v, a) for a in rows]}

    def provenance(self, entity: str, attribute: str, value: str | None = None) -> dict[str, Any]:
        v = self._view(self.at)
        self._check(v, entity, attribute)
        etype = next(a.entity_type for a in v.known() if a.entity == entity)
        c = canonical(etype, attribute, value) if value is not None else None
        if value is not None and c is None:
            raise ToolError(f"{value!r} is not a value of {etype}.{attribute}")
        return {
            "entity": entity,
            "attribute": attribute,
            "told": [_row(v, a) for a in v.provenance(entity, attribute, c)],
        }

    def execute(self, tool: str, arguments: dict[str, Any]) -> str:
        args = dict(arguments)
        if "date" in args:
            args["date_"] = args.pop("date")
        methods: dict[str, Callable[..., dict[str, Any]]] = {
            "current": self.current,
            "as_of": self.as_of,
            "history": self.history,
            "changes_since": self.changes_since,
            "provenance": self.provenance,
        }
        method = methods.get(tool)
        if method is None:
            raise ToolError(f"unknown tool {tool!r}")
        try:
            out = method(**args)
        except TypeError as exc:
            raise ToolError(f"bad arguments for {tool}: {exc}") from exc
        except ValueError as exc:
            raise ToolError(f"bad value for {tool}: {exc}") from exc
        return json.dumps(out, ensure_ascii=False)


def reference_answer(tools: LogTools, q: Mapping[str, Any], script: Script) -> Any:
    """What the tools say, in the question's form, asked the way an agent would (what tests compare with the
    gold; C3-oracle's log must answer every question this way)."""
    entity, attribute = str(q["entity"]), q["attribute"]
    if q["form"] == "decision":
        status = tools.current(entity, "status")["values"]
        ok = bool(status) and status[0]["value"] == "qa_review"
        for etype in ("deviation", "oos"):
            for item in tools.current(entity_type=etype, attribute="batch", value=entity)["entities"]:
                s = tools.current(item, "status")["values"]
                ok = ok and not (s and s[0]["value"] == "open")
        return "yes" if ok else "no"
    if q["form"] == "values":
        return [r["value"] for r in tools.changes_since(entity, attribute, str(q["asked"]))["changes"]]
    if q["form"] == "provenance":
        value = script.event(q["gold"]["event"]).value
        told = tools.provenance(entity, attribute, value)["told"]
        return [(r["told_by"], r["learned_on"]) for r in told]
    if q.get("asked") and (q["type"] == "M2" or q.get("variant") == "as_of"):
        row = tools.as_of(entity, attribute, str(q["asked"]))["value"]
        return row["value"] if row else None
    rows = tools.current(entity, attribute)["values"]
    return rows[0]["value"] if rows else None
