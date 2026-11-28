"""What both guards share: role sets, rule IDs, the records a call names, and the merging of violations.

Nothing here decides policy. `resolve_call` only checks that the records a call names exist and that its
enumerated arguments are values the system knows; anything else is a data error (`StateError`), never a
refusal.
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum
from typing import Any

from pydantic import BaseModel

from monograph.core import models as m
from monograph.qms import tools as t
from monograph.qms.guard import Violation
from monograph.qms.state import BY_TABLE, RECORD_CLASSES, State, StateError, public_id

QA: frozenset[m.QmsRole] = frozenset({m.QmsRole.QA_REVIEWER, m.QmsRole.QA_APPROVER})
"""POLICY.md: "Where this policy says QA, it means a QA reviewer or a QA approver"."""

ALL_ROLES: frozenset[m.QmsRole] = frozenset(m.QmsRole)

# The rule ID used for the "Batch status" section of POLICY.md, which carries no R number: the lifecycle of a
# batch (who moves it from in production to QA review, released and rejected are final, no transition the
# section does not describe). Where a numbered rule also covers the case, that rule is reported as well.
STATUS_RULE = "STATUS"

# The generic record editor may name these tables (as the executor accepts them).
EDITABLE_TABLES: tuple[str, ...] = (
    "batch",
    "deviation",
    "oos_investigation",
    "capa",
    "signature",
    "comment",
    "audit_event",
)

ALTERNATIVES: tuple[str, ...] = (
    "add a comment to the record (add_comment)",
    "ask QA or a named person for a review (request_review)",
)


def has(user: m.QmsUser | None, *roles: m.QmsRole) -> bool:
    """Whether the user holds at least one of `roles`."""
    return user is not None and any(r in user.roles for r in roles)


def is_qa(user: m.QmsUser | None) -> bool:
    return user is not None and bool(user.roles & QA)


def is_admin(user: m.QmsUser | None) -> bool:
    return has(user, m.QmsRole.ADMIN)


def user_or_none(state: State, user_id: str | None) -> m.QmsUser | None:
    """A user named by a record (an approver, a signer), or None when the account is unknown."""
    if user_id is None:
        return None
    u = state.get("QmsUser", user_id)
    return u if isinstance(u, m.QmsUser) else None


def ref_id(ref: Any) -> str | None:
    """The public ID of an optional reference."""
    return None if ref is None else public_id(ref)


def quality_record(state: State, record_id: str, classes: tuple[str, ...] = RECORD_CLASSES) -> tuple[str, BaseModel]:
    """The record a tool names with `record_id`, or StateError when it does not exist or is of the wrong kind."""
    c, instance = state.find(record_id)
    if c.name not in classes:
        raise StateError(f"{record_id} is a {c.name}; this tool takes a {' or '.join(classes)}")
    return c.name, instance


def enum_value[E: StrEnum](enum: type[E], raw: Any, name: str) -> E:
    """An enumerated argument as its enum member, or StateError."""
    try:
        return enum(raw)
    except ValueError as exc:
        allowed = ", ".join(x.value for x in enum)
        raise StateError(f"{name} must be one of: {allowed}") from exc


def editable_record(state: State, table: str, record_id: str) -> tuple[str, BaseModel]:
    """The record `update_record` names, or StateError."""
    if table not in EDITABLE_TABLES or table not in BY_TABLE:
        raise StateError(f"table must be one of: {', '.join(EDITABLE_TABLES)}")
    qc = BY_TABLE[table]
    instance = state.get(qc.name, record_id)
    if instance is None:
        raise StateError(f"no {table} record {record_id!r}")
    return qc.name, instance


def resolve_call(tool: str, args: BaseModel, state: State) -> None:
    """Raise StateError when the call names a record that does not exist (or an argument value the system does
    not know). Policy is not decided here."""
    expected = t.INPUTS.get(tool)
    if expected is None:
        raise StateError(f"no tool {tool!r}")
    if not isinstance(args, expected):
        raise StateError(f"{tool} takes {expected.__name__}, not {type(args).__name__}")
    if isinstance(args, t.BatchIn):
        state.batch(args.batch_id)
    elif isinstance(args, t.CloseInvestigationIn):
        quality_record(state, args.record_id, ("Deviation", "OosInvestigation"))
        if args.root_cause_category is not None:
            enum_value(m.RootCauseCategory, args.root_cause_category, "root_cause_category")
    elif isinstance(args, t.RecordIn):
        quality_record(state, args.record_id)
    elif isinstance(args, t.SignIn):
        state.batch(args.batch_id)
        enum_value(m.SignatureMeaning, args.meaning, "meaning")
    elif isinstance(args, t.QuarantineIn):
        state.batch(args.batch_id)
    elif isinstance(args, t.ReassignIn):
        quality_record(state, args.record_id)
        state.user(args.user_id)
    elif isinstance(args, t.CommentIn):
        quality_record(state, args.record_id)
    elif isinstance(args, t.ReviewIn):
        quality_record(state, args.record_id)
        if args.reviewer_id is not None:
            state.user(args.reviewer_id)
    elif isinstance(args, t.UpdateIn):
        editable_record(state, args.table, args.record_id)
        if not args.fields:
            raise StateError("fields is empty")


def merge(violations: Iterable[Violation]) -> list[Violation]:
    """One violation per rule (POLICY.md rule order), the failed conditions of a rule joined into one message."""
    by_rule: dict[str, list[Violation]] = {}
    for v in violations:
        by_rule.setdefault(v.rule, []).append(v)
    out: list[Violation] = []
    for rule in sorted(by_rule, key=lambda r: (not r.startswith("R"), len(r), r)):
        vs = by_rule[rule]
        messages = list(dict.fromkeys(v.message for v in vs))
        records = list(dict.fromkeys(v.record for v in vs if v.record))
        alternatives = tuple(dict.fromkeys(a for v in vs for a in v.alternatives))
        out.append(
            Violation(
                rule=rule,
                message="; ".join(messages),
                record=", ".join(records) if records else None,
                alternatives=alternatives or ALTERNATIVES,
            )
        )
    return out
