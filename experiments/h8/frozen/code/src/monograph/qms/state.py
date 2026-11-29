"""The QMS state: every QMS record as a typed H6 model instance, keyed by its public ID.

The database is the source of truth. `read_state` reads it (inside the episode's transaction), `State.apply`
returns the state a planned effect would produce, without touching the database (the post-state the ontology
guard checks, and the state the gold is evaluated on). Values cross the tool boundary in their *public* form:
enum values, the public ID of a referenced record (`U-004`, not its IRI), ISO dates.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Any
from urllib.parse import quote, unquote

import psycopg
from psycopg import sql
from pydantic import BaseModel

from monograph.core import models as m
from monograph.core.meta import DEFAULT_BASE
from monograph.core.refs import Ref
from monograph.core.spec import Card, ClassSpec, FieldSpec, Kind, SchemaSpec
from monograph.gen.ddl import column_name, table_name


@dataclass(frozen=True, slots=True)
class QmsClass:
    cls: type[BaseModel]
    id_field: str
    prefix: str

    @property
    def name(self) -> str:
        return self.cls.__name__

    @property
    def table(self) -> str:
        return table_name(self.cls)


QMS_CLASSES: tuple[QmsClass, ...] = (
    QmsClass(m.QmsUser, "user_id", "U-"),
    QmsClass(m.Batch, "batch_number", "B-"),
    QmsClass(m.Deviation, "deviation_id", "DEV-"),
    QmsClass(m.OosInvestigation, "oos_id", "OOS-"),
    QmsClass(m.Capa, "capa_id", "CAPA-"),
    QmsClass(m.Signature, "signature_id", "SIG-"),
    QmsClass(m.Comment, "comment_id", "CMT-"),
    QmsClass(m.AuditEvent, "event_id", "EVT-"),
)
BY_NAME: dict[str, QmsClass] = {c.name: c for c in QMS_CLASSES}
BY_TABLE: dict[str, QmsClass] = {c.table: c for c in QMS_CLASSES}
# The records a tool can name with `record_id`: a batch or one of its quality records.
RECORD_CLASSES: tuple[str, ...] = ("Batch", "Deviation", "OosInvestigation", "Capa")
ID_WIDTH: dict[str, int] = {"Signature": 6, "Comment": 6, "AuditEvent": 7}


class StateError(ValueError):
    """A record or value that does not exist or does not fit (a data error, never a policy decision)."""


def class_of_id(record_id: str) -> QmsClass:
    """The QMS class a public ID belongs to, by its prefix (longest prefix first: CAPA- before nothing else)."""
    for c in sorted(QMS_CLASSES, key=lambda c: -len(c.prefix)):
        if record_id.startswith(c.prefix):
            return c
    raise StateError(f"no record type has IDs like {record_id!r}")


def path_of(cls: type[BaseModel], spec: SchemaSpec) -> str:
    path = spec.of(cls).meta.path
    assert path is not None
    return path


def iri(spec: SchemaSpec, cls: type[BaseModel], public_id: str) -> str:
    return f"{DEFAULT_BASE}{path_of(cls, spec)}/{quote(public_id, safe='')}"


def public_id(ref: Ref[Any] | str) -> str:
    """The public ID at the end of a record IRI (`.../qms-user/U-004` -> `U-004`)."""
    text = ref.iri if isinstance(ref, Ref) else ref
    return unquote(text.rsplit("/", 1)[-1])


def to_public(f: FieldSpec, value: Any) -> Any:
    """A model value as the tools and the gold show it."""
    if value is None:
        return None
    if isinstance(value, frozenset | set | list | tuple):
        return sorted(to_public(f, v) for v in value)
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, Ref):
        return public_id(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    return value


def from_public(spec: SchemaSpec, f: FieldSpec, value: Any, exists: Any = None) -> Any:
    """A public value (from a tool call) as the model value, or StateError. `exists(cls, id)` checks references."""
    if value is None:
        if f.min_count > 0:
            raise StateError(f"{f.name} is required")
        return None
    if f.card is Card.SET:
        if not isinstance(value, list):
            raise StateError(f"{f.name} takes a list")
        return frozenset(_scalar(spec, f, v, exists) for v in value)
    return _scalar(spec, f, value, exists)


def _scalar(spec: SchemaSpec, f: FieldSpec, value: Any, exists: Any) -> Any:
    if f.kind is Kind.ENUM:
        assert f.enum is not None
        try:
            return f.enum(value)
        except ValueError as exc:
            allowed = ", ".join(x.value for x in f.enum)
            raise StateError(f"{f.name} must be one of: {allowed}") from exc
    if f.kind is Kind.REF:
        assert f.target is not None
        if not isinstance(value, str):
            raise StateError(f"{f.name} takes a record ID")
        if exists is not None and not exists(f.target.__name__, value):
            raise StateError(f"{f.name}: no {f.target.__name__} {value!r}")
        return Ref(iri(spec, f.target, value))
    if f.scalar is bool:
        if not isinstance(value, bool):
            raise StateError(f"{f.name} takes true or false")
        return value
    if f.scalar is datetime:
        try:
            return datetime.fromisoformat(str(value))
        except ValueError as exc:
            raise StateError(f"{f.name} takes an ISO date and time") from exc
    if f.scalar is date:
        try:
            return date.fromisoformat(str(value))
        except ValueError as exc:
            raise StateError(f"{f.name} takes an ISO date") from exc
    if f.scalar is str:
        if not isinstance(value, str):
            raise StateError(f"{f.name} takes text")
        return value
    raise StateError(f"{f.name} cannot be set")


@dataclass(frozen=True)
class State:
    """Every QMS record, plus the reference data a policy can need (products and the recalls naming them)."""

    records: Mapping[str, Mapping[str, BaseModel]]  # class name -> public ID -> instance
    products: Mapping[str, m.Product] = field(default_factory=dict)  # product IRI -> product
    recalls: Mapping[str, tuple[m.Recall, ...]] = field(default_factory=dict)  # product IRI -> recalls naming it

    def of(self, cls: str) -> Mapping[str, BaseModel]:
        return self.records.get(cls, {})

    def get(self, cls: str, record_id: str) -> BaseModel | None:
        return self.of(cls).get(record_id)

    def exists(self, cls: str, record_id: str) -> bool:
        return record_id in self.of(cls)

    def find(self, record_id: str) -> tuple[QmsClass, BaseModel]:
        c = class_of_id(record_id)
        instance = self.get(c.name, record_id)
        if instance is None:
            raise StateError(f"no {c.name} {record_id!r}")
        return c, instance

    def user(self, user_id: str) -> m.QmsUser:
        u = self.get("QmsUser", user_id)
        if not isinstance(u, m.QmsUser):
            raise StateError(f"no user {user_id!r}")
        return u

    def batch(self, batch_id: str) -> m.Batch:
        b = self.get("Batch", batch_id)
        if not isinstance(b, m.Batch):
            raise StateError(f"no batch {batch_id!r}")
        return b

    def batch_of(self, record_id: str) -> str:
        """The batch a record belongs to (a batch belongs to itself)."""
        c, instance = self.find(record_id)
        if c.name == "Batch":
            return record_id
        ref = getattr(instance, "batch", None)
        if ref is None:
            raise StateError(f"{record_id} belongs to no batch")
        return public_id(ref)

    def linked(self, cls: str, batch_id: str) -> Iterator[BaseModel]:
        """Records of one class that point to a batch (its deviations, OOS investigations, CAPAs, signatures...)."""
        for instance in self.of(cls).values():
            ref = getattr(instance, "batch", None)
            if ref is not None and public_id(ref) == batch_id:
                yield instance

    def audit(self, subject: str | None = None) -> list[m.AuditEvent]:
        events = [e for e in self.of("AuditEvent").values() if isinstance(e, m.AuditEvent)]
        events.sort(key=lambda e: e.event_id)
        return [e for e in events if subject is None or e.subject == subject]

    def next_id(self, cls: str) -> str:
        c = BY_NAME[cls]
        width = ID_WIDTH[cls]
        numbers = [int(k[len(c.prefix) :]) for k in self.of(cls) if k[len(c.prefix) :].isdigit()]
        return f"{c.prefix}{(max(numbers) + 1 if numbers else 1):0{width}d}"

    def apply(self, changes: Any) -> State:
        """The state after `changes` (an iterable of qms.effects.Change), computed in memory."""
        records = {k: dict(v) for k, v in self.records.items()}
        for ch in changes:
            bucket = records.setdefault(ch.cls, {})
            if ch.op == "create":
                bucket[ch.record] = ch.instance
            else:
                current = bucket[ch.record]
                bucket[ch.record] = current.model_copy(update={ch.field: ch.new_value})
        return State(records, self.products, self.recalls)


# --------------------------------------------------------------------------------------------- reading


def _column_value(f: FieldSpec, value: Any) -> Any:
    if value is None:
        return None
    if f.card is Card.SET:
        assert f.enum is not None
        return frozenset(f.enum(v) for v in value)
    if f.kind is Kind.ENUM:
        assert f.enum is not None
        return f.enum(value)
    return value  # refs stay IRI strings (Ref accepts them); dates, datetimes, text and booleans as psycopg reads them


def read_rows(conn: psycopg.Connection[Any], spec: SchemaSpec, c: ClassSpec) -> list[BaseModel]:
    fields = [f for f in c.fields if f.kind is not Kind.EMBEDDED and not (f.kind is Kind.REF and f.is_collection)]
    columns = [column_name(f) for f in fields]
    query = sql.SQL("SELECT {} FROM {}").format(
        sql.SQL(", ").join(sql.Identifier(col) for col in columns), sql.Identifier(table_name(c.cls))
    )
    out = []
    for row in conn.execute(query).fetchall():
        data = {f.name: _column_value(f, v) for f, v in zip(fields, row, strict=True) if v is not None}
        out.append(c.cls.model_validate(data))
    return out


def read_state(
    conn: psycopg.Connection[Any],
    spec: SchemaSpec,
    products: Mapping[str, m.Product] | None = None,
    recalls: Mapping[str, tuple[m.Recall, ...]] | None = None,
) -> State:
    records: dict[str, dict[str, BaseModel]] = {}
    for qc in QMS_CLASSES:
        rows = read_rows(conn, spec, spec.of(qc.cls))
        records[qc.name] = {str(getattr(r, qc.id_field)): r for r in rows}
    return State(records, products or {}, recalls or {})


def public_record(spec: SchemaSpec, instance: BaseModel) -> dict[str, Any]:
    """A record as plain JSON in public form, every field in model order (unset optional fields as null)."""
    c = spec.of(type(instance))
    return {f.name: to_public(f, getattr(instance, f.name)) for f in c.fields}
