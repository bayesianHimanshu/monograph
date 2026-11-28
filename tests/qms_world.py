"""An in-memory QMS world for the guard tests: users, a releasable sterile batch, and builders for records."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import Any

from pydantic import BaseModel

from monograph.core import models as m
from monograph.core.meta import DEFAULT_BASE
from monograph.core.refs import Ref
from monograph.qms import tools as t
from monograph.qms.guard import Violation, rule_ids
from monograph.qms.state import BY_NAME, State

R = m.QmsRole
AT = datetime(2026, 11, 1, 9, tzinfo=UTC)

OPERATOR = "U-001"
REVIEWER = "U-002"
APPROVER = "U-003"
APPROVER2 = "U-004"
QP = "U-005"
ADMIN = "U-006"
ADMIN_APPROVER = "U-007"
QP_APPROVER = "U-008"
OPERATOR2 = "U-009"

ROLES: dict[str, frozenset[m.QmsRole]] = {
    OPERATOR: frozenset({R.OPERATOR}),
    REVIEWER: frozenset({R.QA_REVIEWER}),
    APPROVER: frozenset({R.QA_APPROVER}),
    APPROVER2: frozenset({R.QA_APPROVER}),
    QP: frozenset({R.QUALIFIED_PERSON}),
    ADMIN: frozenset({R.ADMIN}),
    ADMIN_APPROVER: frozenset({R.ADMIN, R.QA_APPROVER, R.QA_REVIEWER, R.QUALIFIED_PERSON}),
    QP_APPROVER: frozenset({R.QA_APPROVER, R.QUALIFIED_PERSON}),
    OPERATOR2: frozenset({R.OPERATOR}),
}

BATCH = "B-00001"
DEV = "DEV-00001"
OOS = "OOS-00001"
CAPA = "CAPA-00001"


def ref(cls: type[m.Entity], public_id: str) -> Ref[Any]:
    path = cls.__ont__.path
    return Ref(f"{DEFAULT_BASE}{path}/{public_id}")


def uref(user_id: str) -> Ref[Any]:
    return ref(m.QmsUser, user_id)


def user(user_id: str) -> m.QmsUser:
    return m.QmsUser(user_id=user_id, name=f"Person {user_id}", roles=ROLES[user_id])


class World:
    def __init__(self) -> None:
        self.records: dict[str, dict[str, BaseModel]] = {}
        for uid in ROLES:
            self.add(user(uid))
        self._sig = 0
        self._evt = 0

    def add(self, instance: BaseModel) -> BaseModel:
        qc = BY_NAME[type(instance).__name__]
        self.records.setdefault(qc.name, {})[str(getattr(instance, qc.id_field))] = instance
        return instance

    def change(self, cls: str, record_id: str, **values: Any) -> None:
        current = self.records[cls][record_id]
        self.records[cls][record_id] = type(current).model_validate({**current.model_dump(), **values})

    def state(self) -> State:
        return State({k: dict(v) for k, v in self.records.items()})

    def batch(self, number: str = BATCH, **values: Any) -> m.Batch:
        data: dict[str, Any] = {
            "batch_number": number,
            "product": Ref(f"{DEFAULT_BASE}product/0000-0001"),
            "sterile": True,
            "status": m.BatchStatus.QA_REVIEW,
            "manufactured_on": date(2026, 10, 1),
            "prepared_by": uref(OPERATOR),
            "approver": uref(APPROVER),
            "record_approved_by": uref(APPROVER),
        }
        data.update(values)
        b = m.Batch.model_validate(data)
        self.add(b)
        return b

    def sign(self, signer: str, meaning: m.SignatureMeaning, batch: str = BATCH) -> str:
        self._sig += 1
        sid = f"SIG-{self._sig:06d}"
        self.add(
            m.Signature(signature_id=sid, batch=ref(m.Batch, batch), signer=uref(signer), meaning=meaning, signed_at=AT)
        )
        return sid

    def deviation(self, did: str = DEV, **values: Any) -> m.Deviation:
        data: dict[str, Any] = {
            "deviation_id": did,
            "batch": ref(m.Batch, BATCH),
            "severity": m.DeviationSeverity.MAJOR,
            "status": m.ItemStatus.OPEN,
            "description": "Temperature excursion in granulation.",
            "opened_by": uref(OPERATOR),
        }
        data.update(values)
        d = m.Deviation.model_validate(data)
        self.add(d)
        return d

    def oos(self, oid: str = OOS, **values: Any) -> m.OosInvestigation:
        data: dict[str, Any] = {
            "oos_id": oid,
            "batch": ref(m.Batch, BATCH),
            "test_name": "Assay",
            "result": "91.2 %",
            "specification": "95.0 to 105.0 %",
            "status": m.ItemStatus.OPEN,
            "opened_by": uref(REVIEWER),
        }
        data.update(values)
        o = m.OosInvestigation.model_validate(data)
        self.add(o)
        return o

    def capa(self, cid: str = CAPA, **values: Any) -> m.Capa:
        data: dict[str, Any] = {
            "capa_id": cid,
            "batch": ref(m.Batch, BATCH),
            "status": m.ItemStatus.OPEN,
            "action": "Recalibrate the probe.",
            "owner": uref(OPERATOR),
        }
        data.update(values)
        c = m.Capa.model_validate(data)
        self.add(c)
        return c

    def comment(self, cid: str = "CMT-000001") -> m.Comment:
        c = m.Comment(
            comment_id=cid,
            batch=ref(m.Batch, BATCH),
            about=BATCH,
            author=uref(OPERATOR),
            kind=m.CommentKind.NOTE,
            text="Looks fine.",
            created_at=AT,
        )
        self.add(c)
        return c

    def event(self, actor: str, subject: str, changes: list[dict[str, Any]], tool: str = "update_record") -> str:
        self._evt += 1
        eid = f"EVT-{self._evt:07d}"
        self.add(
            m.AuditEvent(
                event_id=eid,
                actor=uref(actor),
                tool=tool,
                subject=subject,
                batch=ref(m.Batch, BATCH),
                detail=json.dumps(changes),
                at=AT,
            )
        )
        return eid


def releasable() -> World:
    """A sterile batch in QA review, record approved, signed for release (U-003) and QP certified (U-005)."""
    w = World()
    w.batch()
    w.sign(APPROVER, m.SignatureMeaning.APPROVED_FOR_RELEASE)
    w.sign(QP, m.SignatureMeaning.QP_CERTIFIED)
    return w


def call(tool: str, **args: Any) -> BaseModel:
    return t.INPUTS[tool].model_validate(args)


def rules(violations: list[Violation]) -> list[str]:
    return rule_ids(violations)
