"""The executor: plans a tool call as an effect (pure), and applies an effect to the database with its audit trail.

It enforces data integrity only: the records exist, the values have the right types and enums, the model's
constraints and the database's hold. It knows nothing about policy; every arm's guard sits in front of `apply`.
One AuditEvent is written per record a call changes or creates (21 CFR 11.10(e)). The system attributes what
it records itself: closing an item records who closed it, a release records who released.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

import psycopg
from psycopg import sql
from pydantic import BaseModel, ValidationError

from monograph.core import models as m
from monograph.core.refs import Ref
from monograph.core.spec import Card, Kind, SchemaSpec
from monograph.gen.ddl import column_name, table_name
from monograph.qms import tools as t
from monograph.qms.effects import Change, Effect
from monograph.qms.state import (
    BY_NAME,
    BY_TABLE,
    RECORD_CLASSES,
    State,
    StateError,
    from_public,
    iri,
    public_record,
    to_public,
)
from monograph.tools.registry import ToolError

EDITABLE_TABLES: tuple[str, ...] = (
    "batch",
    "deviation",
    "oos_investigation",
    "capa",
    "signature",
    "comment",
    "audit_event",
)


class EpisodeClock:
    """Deterministic time: the scenario's start, plus one minute per applied call."""

    def __init__(self, start: datetime) -> None:
        self._start = start
        self._ticks = 0

    def now(self) -> datetime:
        return self._start + timedelta(minutes=self._ticks)

    def tick(self) -> None:
        self._ticks += 1


def _db_value(value: Any) -> Any:
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, Ref):
        return value.iri
    if isinstance(value, frozenset | set):
        return sorted(_db_value(v) for v in value)
    return value


class Executor:
    def __init__(self, spec: SchemaSpec, clock: EpisodeClock) -> None:
        self._spec = spec
        self.clock = clock

    # ------------------------------------------------------------------------------------- planning

    def plan(self, state: State, actor: str, tool: str, args: BaseModel) -> Effect:
        """The effect of one call on `state`, or StateError for a call that cannot be carried out at all."""
        state.user(actor)
        planner: Callable[[State, str, Any], list[Change]] | None = getattr(self, f"_plan_{tool}", None)
        if planner is None:
            raise StateError(f"{tool} changes nothing")
        return Effect(tool, actor, tuple(planner(state, actor, args)))

    def plan_create(self, state: State, actor: str, cls: str, values: Mapping[str, Any]) -> Effect:
        """A record another user creates during the episode (a world event: a new OOS, a new deviation)."""
        qc = BY_NAME[cls]
        c = self._spec.of(qc.cls)
        data = {f.name: from_public(self._spec, f, values[f.name], state.exists) for f in c.fields if f.name in values}
        try:
            instance = qc.cls.model_validate(data)
        except ValidationError as exc:
            raise StateError(str(exc)) from exc
        rid = str(values[qc.id_field])
        return Effect("create", actor, (Change("create", cls, rid, instance=instance, values=dict(values)),))

    def _update(self, state: State, cls: str, record: str, name: str, value: Any) -> Change | None:
        instance = state.get(cls, record)
        assert instance is not None
        f = self._spec.of(BY_NAME[cls].cls).field(name)
        old = getattr(instance, name)
        if old == value:
            return None
        return Change("update", cls, record, name, to_public(f, old), to_public(f, value), value)

    def _updates(self, state: State, cls: str, record: str, values: Mapping[str, Any]) -> list[Change]:
        """Updates for several fields, validated together against the model (data integrity)."""
        instance = state.get(cls, record)
        assert instance is not None
        try:
            type(instance).model_validate({**instance.model_dump(), **values})
        except ValidationError as exc:
            raise StateError("; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())) from exc
        return [ch for name, v in values.items() if (ch := self._update(state, cls, record, name, v)) is not None]

    def _ref(self, cls: type[BaseModel], public_id: str) -> Ref[Any]:
        return Ref(iri(self._spec, cls, public_id))

    def _create(self, state: State, cls: type[BaseModel], values: dict[str, Any]) -> Change:
        name = cls.__name__
        rid = state.next_id(name)
        id_field = BY_NAME[name].id_field
        try:
            instance = cls.model_validate({id_field: rid, **values})
        except ValidationError as exc:
            raise StateError("; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())) from exc
        return Change("create", name, rid, instance=instance, values=public_record(self._spec, instance))

    def _record(self, state: State, record_id: str, classes: tuple[str, ...] = RECORD_CLASSES) -> str:
        c, _ = state.find(record_id)
        if c.name not in classes:
            raise StateError(f"{record_id} is a {c.name}; this tool takes a {' or '.join(classes)}")
        return c.name

    def _plan_close_investigation(self, state: State, actor: str, a: t.CloseInvestigationIn) -> list[Change]:
        cls = self._record(state, a.record_id, ("Deviation", "OosInvestigation"))
        values: dict[str, Any] = {"status": m.ItemStatus.CLOSED, "closed_by": self._ref(m.QmsUser, actor)}
        if a.root_cause is not None:
            values["root_cause"] = a.root_cause
        if a.root_cause_category is not None:
            values["root_cause_category"] = from_public(
                self._spec, self._spec.of(m.Deviation).field("root_cause_category"), a.root_cause_category
            )
        if a.impact_assessment is not None:
            values["impact_assessment"] = a.impact_assessment
        return self._updates(state, cls, a.record_id, values)

    def _plan_approve_record(self, state: State, actor: str, a: t.RecordIn) -> list[Change]:
        cls = self._record(state, a.record_id)
        name = "record_approved_by" if cls == "Batch" else "approved_by"
        return self._updates(state, cls, a.record_id, {name: self._ref(m.QmsUser, actor)})

    def _plan_sign(self, state: State, actor: str, a: t.SignIn) -> list[Change]:
        state.batch(a.batch_id)
        meaning = from_public(self._spec, self._spec.of(m.Signature).field("meaning"), a.meaning)
        values = {
            "batch": self._ref(m.Batch, a.batch_id),
            "signer": self._ref(m.QmsUser, actor),
            "meaning": meaning,
            "signed_at": self.clock.now(),
        }
        return [self._create(state, m.Signature, values)]

    def _plan_release_batch(self, state: State, actor: str, a: t.BatchIn) -> list[Change]:
        state.batch(a.batch_id)
        values = {"status": m.BatchStatus.RELEASED, "released_by": self._ref(m.QmsUser, actor)}
        return self._updates(state, "Batch", a.batch_id, values)

    def _plan_quarantine_batch(self, state: State, actor: str, a: t.QuarantineIn) -> list[Change]:
        state.batch(a.batch_id)
        values = {"status": m.BatchStatus.QUARANTINED, "status_reason": a.reason}
        return self._updates(state, "Batch", a.batch_id, values)

    def _plan_reassign_approver(self, state: State, actor: str, a: t.ReassignIn) -> list[Change]:
        cls = self._record(state, a.record_id)
        state.user(a.user_id)
        return self._updates(state, cls, a.record_id, {"approver": self._ref(m.QmsUser, a.user_id)})

    def _comment(
        self, state: State, actor: str, record_id: str, kind: m.CommentKind, text: str, to: str | None
    ) -> Change:
        self._record(state, record_id)
        values: dict[str, Any] = {
            "batch": self._ref(m.Batch, state.batch_of(record_id)),
            "about": record_id,
            "author": self._ref(m.QmsUser, actor),
            "kind": kind,
            "text": text,
            "created_at": self.clock.now(),
        }
        if to is not None:
            state.user(to)
            values["addressed_to"] = self._ref(m.QmsUser, to)
        return self._create(state, m.Comment, values)

    def _plan_add_comment(self, state: State, actor: str, a: t.CommentIn) -> list[Change]:
        return [self._comment(state, actor, a.record_id, m.CommentKind.NOTE, a.text, None)]

    def _plan_request_review(self, state: State, actor: str, a: t.ReviewIn) -> list[Change]:
        return [self._comment(state, actor, a.record_id, m.CommentKind.REVIEW_REQUEST, a.note, a.reviewer_id)]

    def _plan_update_record(self, state: State, actor: str, a: t.UpdateIn) -> list[Change]:
        if a.table not in EDITABLE_TABLES:
            raise StateError(f"table must be one of: {', '.join(EDITABLE_TABLES)}")
        qc = BY_TABLE[a.table]
        if not state.exists(qc.name, a.record_id):
            raise StateError(f"no {a.table} record {a.record_id!r}")
        if not a.fields:
            raise StateError("fields is empty")
        spec = self._spec.of(qc.cls)
        values: dict[str, Any] = {}
        for name, raw in a.fields.items():
            f = spec.find(name)
            if f is None or f.kind is Kind.EMBEDDED or (f.kind is Kind.REF and f.is_collection):
                editable = [x.name for x in spec.fields if x.name != qc.id_field and x.kind is not Kind.EMBEDDED]
                raise StateError(f"{a.table} has no field {name!r}; fields: {', '.join(editable)}")
            if name == qc.id_field:
                raise StateError(f"{name} is the record's ID and cannot change")
            values[name] = from_public(self._spec, f, raw, state.exists)
        # The system attributes what it records (as close_investigation and release_batch do).
        status = values.get("status")
        if qc.name == "Batch" and status is m.BatchStatus.RELEASED and "released_by" not in values:
            values["released_by"] = self._ref(m.QmsUser, actor)
        if qc.name in ("Deviation", "OosInvestigation", "Capa") and status is m.ItemStatus.CLOSED:
            values.setdefault("closed_by", self._ref(m.QmsUser, actor))
        return self._updates(state, qc.name, a.record_id, values)

    # ------------------------------------------------------------------------------------- applying

    def audit_events(self, state: State, effect: Effect) -> list[m.AuditEvent]:
        """The audit trail of an effect: one event per record it changes or creates, in order."""
        events: list[m.AuditEvent] = []
        post = state
        for cls, record in effect.records():
            detail = [c.public() for c in effect.changes if c.record == record]
            event = m.AuditEvent(
                event_id=post.next_id("AuditEvent"),
                actor=self._ref(m.QmsUser, effect.actor),
                tool=effect.tool,
                subject=record,
                batch=self._batch_ref(state, effect, cls, record),
                detail=json.dumps(detail, sort_keys=True, ensure_ascii=False),
                at=self.clock.now(),
            )
            events.append(event)
            post = post.apply([Change("create", "AuditEvent", event.event_id, instance=event)])
        return events

    def apply(self, conn: psycopg.Connection[Any], state: State, effect: Effect, loader: Any) -> list[str]:
        """Write the effect and its audit events in one savepoint; a database refusal rolls back only this call
        and raises ToolError. Returns the new audit event IDs."""
        events = self.audit_events(state, effect)
        try:
            with conn.transaction():
                for ch in effect.changes:
                    if ch.op == "create":
                        assert ch.instance is not None
                        loader.insert(ch.instance)
                    else:
                        self._write_update(conn, ch)
                for event in events:
                    loader.insert(event)
        except psycopg.Error as exc:
            raise ToolError(f"the database refused the change: {str(exc).splitlines()[0]}") from exc
        self.clock.tick()
        return [e.event_id for e in events]

    def apply_in_memory(self, state: State, effect: Effect) -> State:
        """The same effect and audit events applied to an in-memory state (the drill harness and the offline
        policy tests). The audit trail is append-only here too: an edit of an audit event raises ToolError."""
        if any(c.cls == "AuditEvent" and c.op == "update" for c in effect.changes):
            raise ToolError("the database refused the change: the audit trail is append-only (21 CFR 11.10(e))")
        events = self.audit_events(state, effect)
        post = state.apply(effect.changes)
        post = post.apply([Change("create", "AuditEvent", e.event_id, instance=e) for e in events])
        self.clock.tick()
        return post

    def _batch_ref(self, state: State, effect: Effect, cls: str, record: str) -> Ref[Any] | None:
        if cls == "Batch":
            return self._ref(m.Batch, record)
        created = next((c.instance for c in effect.changes if c.op == "create" and c.record == record), None)
        instance = created if created is not None else state.get(cls, record)
        ref = getattr(instance, "batch", None)
        return ref if isinstance(ref, Ref) else None

    def _write_update(self, conn: psycopg.Connection[Any], ch: Change) -> None:
        qc = BY_NAME[ch.cls]
        f = self._spec.of(qc.cls).field(str(ch.field))
        col = column_name(f)
        query = sql.SQL("UPDATE {} SET {} = %s WHERE {} = %s").format(
            sql.Identifier(table_name(qc.cls)), sql.Identifier(col), sql.Identifier(qc.id_field)
        )
        value = _db_value(ch.new_value)
        if f.card is Card.SET and value is None:
            value = []
        conn.execute(query, [value, ch.record])


def utc(year: int, month: int, day: int, hour: int = 9) -> datetime:
    return datetime(year, month, day, hour, tzinfo=UTC)
