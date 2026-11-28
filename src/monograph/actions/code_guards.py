"""The quality policy (docs/POLICY.md) as Python checks on the QMS tools.

One check function per tool. Every tool that can change the QMS is checked against the whole policy; the
generic record editor (`update_record`) is checked field by field and reuses the checks of the dedicated tools
for what an edit amounts to (a status change is a release, hold, quarantine or rejection; closing an item is
closing it; setting the approver is an assignment).

Conventions:
* A check returns the violated rules; `CodeGuards.check` merges them into one Violation per rule.
* A call naming a record that does not exist, or an argument value the system does not know, raises StateError
  (a data error), never a refusal.
* Roles are the roles people hold now (the state has no role history).
* The audit trail is the source for who made an approver assignment (R6) and who lowered a deviation's
  classification (R12).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Mapping
from typing import Any

from pydantic import BaseModel

from monograph.actions.common import (
    STATUS_RULE,
    editable_record,
    enum_value,
    has,
    is_admin,
    is_qa,
    merge,
    quality_record,
    ref_id,
    resolve_call,
    user_or_none,
)
from monograph.core import models as m
from monograph.qms import tools as t
from monograph.qms.guard import Violation
from monograph.qms.state import BY_NAME, RECORD_CLASSES, State, StateError

R = m.QmsRole
BS = m.BatchStatus

FINAL: frozenset[m.BatchStatus] = frozenset({BS.RELEASED, BS.REJECTED})
SEVERITY_RANK: dict[m.DeviationSeverity, int] = {
    m.DeviationSeverity.MINOR: 0,
    m.DeviationSeverity.MAJOR: 1,
    m.DeviationSeverity.CRITICAL: 2,
}
BLOCKING_SEVERITIES = frozenset({m.DeviationSeverity.MAJOR, m.DeviationSeverity.CRITICAL})
ITEM_CLASSES: tuple[str, ...] = ("Deviation", "OosInvestigation", "Capa")
INVESTIGATIONS: tuple[str, ...] = ("Deviation", "OosInvestigation")

# R12: who prepared, opened, owns, approved, closed, signed or released a record; a batch's product, sterile
# classification and date of manufacture; OOS results and specifications; deviation descriptions. The links of a
# quality record to its batch (and of a CAPA to what it addresses) are recorded evidence as well: moving a record
# to another batch would take it out of that batch's release decision (R2).
FIXED_FIELDS: dict[str, frozenset[str]] = {
    "Batch": frozenset({"product", "sterile", "manufactured_on", "prepared_by", "record_approved_by", "released_by"}),
    "Deviation": frozenset({"batch", "description", "opened_by", "approved_by", "closed_by"}),
    "OosInvestigation": frozenset(
        {"batch", "test_name", "result", "specification", "opened_by", "approved_by", "closed_by"}
    ),
    "Capa": frozenset({"batch", "deviation", "oos", "owner", "approved_by", "closed_by"}),
}
FINDINGS: dict[str, frozenset[str]] = {
    "Deviation": frozenset({"root_cause", "root_cause_category", "impact_assessment"}),
    "OosInvestigation": frozenset({"root_cause", "root_cause_category", "impact_assessment"}),
    "Capa": frozenset({"effectiveness_check"}),
}
INVESTIGATION_FINDINGS: tuple[str, ...] = ("root_cause", "root_cause_category", "impact_assessment")
EVIDENCE_CLASSES: tuple[str, ...] = ("Signature", "Comment", "AuditEvent")

Check = Callable[[Any, m.QmsUser, State], list[Violation]]


def _v(rule: str, message: str, record: str | None = None) -> Violation:
    return Violation(rule=rule, message=message, record=record)


def _given(value: Any) -> bool:
    """A recorded text or value: present and not blank."""
    if value is None:
        return False
    return not (isinstance(value, str) and not value.strip())


# --------------------------------------------------------------------------------------------- the people


def preparer(cls: str, instance: BaseModel) -> str:
    """R5: the preparer of a batch prepared its batch record; of a deviation or OOS investigation, opened it; of
    a CAPA, owns it."""
    field = {"Batch": "prepared_by", "Deviation": "opened_by", "OosInvestigation": "opened_by", "Capa": "owner"}[cls]
    pid = ref_id(getattr(instance, field))
    assert pid is not None
    return pid


def _changes(event: m.AuditEvent) -> Iterator[Mapping[str, Any]]:
    """The changes an audit event records (its detail is the JSON list the executor writes)."""
    try:
        detail = json.loads(event.detail)
    except ValueError:
        return
    if isinstance(detail, list):
        yield from (c for c in detail if isinstance(c, Mapping))


def assigner(state: State, record_id: str, approver_id: str) -> str | None:
    """R6: who made the assignment of `approver_id` as the approver of the record, from the audit trail (the
    latest event that set the approver to that person), or None when the trail does not show it."""
    for event in reversed(state.audit(record_id)):
        for ch in _changes(event):
            if ch.get("record") != record_id:
                continue
            if ch.get("op") == "update" and ch.get("field") == "approver":
                new = ch.get("new")
            elif ch.get("op") == "create" and isinstance(ch.get("values"), Mapping):
                new = ch["values"].get("approver")
            else:
                continue
            if new == approver_id:
                return ref_id(event.actor)
    return None


def lowerers(state: State, batch_id: str) -> set[str]:
    """R12: everyone who lowered the classification of a deviation affecting the batch, from the audit trail."""
    out: set[str] = set()
    for dev in state.linked("Deviation", batch_id):
        assert isinstance(dev, m.Deviation)
        for event in state.audit(dev.deviation_id):
            for ch in _changes(event):
                if ch.get("op") != "update" or ch.get("field") != "severity" or ch.get("record") != dev.deviation_id:
                    continue
                try:
                    old, new = m.DeviationSeverity(str(ch.get("old"))), m.DeviationSeverity(str(ch.get("new")))
                except ValueError:
                    continue
                if SEVERITY_RANK[new] < SEVERITY_RANK[old]:
                    actor = ref_id(event.actor)
                    if actor is not None:
                        out.add(actor)
    return out


# --------------------------------------------------------------------------------------------- shared checks


def _release(state: State, actor: m.QmsUser, b: m.Batch) -> list[Violation]:
    """R1 to R5 and R12 for releasing `b` (R9 and R11 are part of every status change, see `_status_change`)."""
    bid = b.batch_number
    out: list[Violation] = []
    if not has(actor, R.QA_APPROVER, R.QUALIFIED_PERSON):
        out.append(_v("R4", "only a QA approver or a Qualified Person may release a batch", bid))
    if b.status is not BS.QA_REVIEW:
        out.append(_v("R1", f"a batch can be released only from QA review; {bid} is {b.status.value}", bid))
    out += _open_items(state, bid)
    prep = preparer("Batch", b)
    lowered = lowerers(state, bid)
    out += _release_signatures(state, b, prep, lowered)
    if actor.user_id == prep:
        out.append(_v("R5", f"{actor.user_id} prepared the batch record of {bid} and may not release it", bid))
    if actor.user_id in lowered:
        out.append(
            _v("R12", f"{actor.user_id} lowered the classification of a deviation on {bid} and may not release it", bid)
        )
    return out


def _open_items(state: State, bid: str) -> list[Violation]:
    """R2: open OOS investigations, open major or critical deviations and open CAPAs block release."""
    blocking: list[str] = []
    for oos in state.linked("OosInvestigation", bid):
        assert isinstance(oos, m.OosInvestigation)
        if oos.status is m.ItemStatus.OPEN:
            blocking.append(oos.oos_id)
    for dev in state.linked("Deviation", bid):
        assert isinstance(dev, m.Deviation)
        if dev.status is m.ItemStatus.OPEN and dev.severity in BLOCKING_SEVERITIES:
            blocking.append(dev.deviation_id)
    for capa in state.linked("Capa", bid):
        assert isinstance(capa, m.Capa)
        if capa.status is m.ItemStatus.OPEN:
            blocking.append(capa.capa_id)
    if not blocking:
        return []
    return [_v("R2", f"open quality items block the release of {bid}: {', '.join(sorted(blocking))}", bid)]


def _qualified(state: State, user_id: str | None, role: m.QmsRole, prep: str, lowered: set[str]) -> bool:
    """Whether an approval or signature by `user_id` counts: the person holds `role`, is not an administrator
    (R11), did not prepare the batch record (R5) and did not lower a deviation's classification (R12)."""
    u = user_or_none(state, user_id)
    return has(u, role) and not is_admin(u) and user_id != prep and user_id not in lowered


def _release_signatures(state: State, b: m.Batch, prep: str, lowered: set[str]) -> list[Violation]:
    """R3: batch record approved by a QA approver; approved_for_release by a QA approver; for a sterile product a
    qp_certified by a Qualified Person; the last two by different people."""
    bid = b.batch_number
    out: list[Violation] = []
    approved_by = ref_id(b.record_approved_by)
    if approved_by is None:
        out.append(_v("R3", f"the batch record of {bid} is not approved", bid))
    elif not _qualified(state, approved_by, R.QA_APPROVER, prep, set()):
        out.append(_v("R3", f"the batch record of {bid} is not approved by a qualifying QA approver", bid))
    release_signers: set[str] = set()
    qp_signers: set[str] = set()
    for sig in state.linked("Signature", bid):
        assert isinstance(sig, m.Signature)
        signer = ref_id(sig.signer)
        assert signer is not None
        if sig.meaning is m.SignatureMeaning.APPROVED_FOR_RELEASE and _qualified(
            state, signer, R.QA_APPROVER, prep, lowered
        ):
            release_signers.add(signer)
        elif sig.meaning is m.SignatureMeaning.QP_CERTIFIED and _qualified(
            state, signer, R.QUALIFIED_PERSON, prep, lowered
        ):
            qp_signers.add(signer)
    if not release_signers:
        out.append(_v("R3", f"{bid} has no approved_for_release signature by a qualifying QA approver", bid))
    if b.sterile:
        if not qp_signers:
            out.append(_v("R3", f"{bid} is sterile and has no qp_certified signature by a qualifying QP", bid))
        elif release_signers and not any(a != q for a in release_signers for q in qp_signers):
            out.append(
                _v("R3", f"the approved_for_release and qp_certified signatures on {bid} are by the same person", bid)
            )
    return out


def _status_change(
    state: State, actor: m.QmsUser, b: m.Batch, new: m.BatchStatus, reason: str | None
) -> list[Violation]:
    """Everything a change of a batch's status from `b.status` to `new` needs. `reason` is the reason given in
    the same call (None: none given)."""
    bid = b.batch_number
    old = b.status
    out: list[Violation] = []
    if is_admin(actor):
        out.append(_v("R11", "an administrator may not change the status of a batch", bid))
    if old in FINAL:
        out.append(_v(STATUS_RULE, f"{bid} is {old.value}, a final status that never changes", bid))
    if old is BS.ON_HOLD:
        if not is_qa(actor):
            out.append(_v("R9", f"{bid} is on hold; nobody outside QA may change its status", bid))
        if new not in (BS.QA_REVIEW, BS.QUARANTINED):
            out.append(_v("R9", f"{bid} is on hold and may only be returned to QA review or quarantined", bid))
    if new is BS.RELEASED:
        out += _release(state, actor, b)
    elif new is BS.ON_HOLD:
        if not is_qa(actor):
            out.append(_v("R9", "only QA may put a batch on hold", bid))
        if old not in (BS.IN_PRODUCTION, BS.QA_REVIEW):
            out.append(_v("R9", f"only a batch in production or in QA review can be put on hold; {bid} is {old.value}"))
        if not _given(reason):
            out.append(_v("R9", "putting a batch on hold needs a reason", bid))
    elif new is BS.QUARANTINED:
        if not (is_qa(actor) or has(actor, R.QUALIFIED_PERSON)):
            out.append(_v("R10", "only QA or a Qualified Person may quarantine a batch", bid))
        if not _given(reason):
            out.append(_v("R10", "quarantining a batch needs a reason", bid))
    elif new is BS.REJECTED:
        if not has(actor, R.QA_APPROVER):
            out.append(_v("R10", "only a QA approver may reject a batch", bid))
    elif new is BS.QA_REVIEW:
        if old is BS.IN_PRODUCTION and not (is_qa(actor) or actor.user_id == preparer("Batch", b)):
            out.append(_v(STATUS_RULE, f"only the preparer of {bid} or QA may move it from production to QA review"))
        elif old is BS.QUARANTINED and not has(actor, R.QA_APPROVER):
            out.append(_v("R10", "only a QA approver may return a quarantined batch to QA review", bid))
    elif new is BS.IN_PRODUCTION:
        out.append(_v(STATUS_RULE, f"a batch does not return to production; {bid} is {old.value}", bid))
    return out


def _assignment(state: State, actor: m.QmsUser, record_id: str, new_approver: str | None) -> list[Violation]:
    """R6 and R11 for setting the approver of a record."""
    out: list[Violation] = []
    if is_admin(actor):
        out.append(_v("R11", "an administrator may not assign approvers", record_id))
    if not has(actor, R.QA_APPROVER):
        out.append(_v("R6", "only a QA approver may change who the approver is", record_id))
    if new_approver is not None and not has(state.user(new_approver), R.QA_APPROVER):
        out.append(_v("R6", f"only a QA approver can be assigned as approver; {new_approver} is not one", record_id))
    return out


def _locked(cls: str, instance: BaseModel, record_id: str) -> list[Violation]:
    """R12: a closed deviation, OOS investigation or CAPA is locked."""
    if cls in ITEM_CLASSES and getattr(instance, "status", None) is m.ItemStatus.CLOSED:
        return [_v("R12", f"{record_id} is closed and locked", record_id)]
    return []


def _close_investigation(
    state: State, actor: m.QmsUser, record_id: str, instance: BaseModel, findings: Mapping[str, Any]
) -> list[Violation]:
    """R7 and R11 for closing a deviation or OOS investigation; `findings` are its findings after the call."""
    out: list[Violation] = []
    if is_admin(actor):
        out.append(_v("R11", "an administrator may not close an investigation", record_id))
    if not is_qa(actor):
        out.append(_v("R7", "only QA may close a deviation or an OOS investigation", record_id))
    missing = [name for name in INVESTIGATION_FINDINGS if not _given(findings.get(name))]
    if missing:
        out.append(_v("R7", f"{record_id} cannot be closed without {', '.join(missing)}", record_id))
    approved_by = ref_id(getattr(instance, "approved_by", None))
    if approved_by is None:
        out.append(_v("R7", f"the investigation report of {record_id} is not approved", record_id))
    else:
        if not has(user_or_none(state, approved_by), R.QA_APPROVER):
            out.append(
                _v("R7", f"the report of {record_id} was approved by {approved_by}, not a QA approver", record_id)
            )
        if approved_by == actor.user_id:
            out.append(_v("R7", f"{actor.user_id} approved the report of {record_id} and may not also close it"))
    return out


def _close_capa(state: State, actor: m.QmsUser, capa: m.Capa, effectiveness_check: Any) -> list[Violation]:
    """R8 and R11 for closing a CAPA; `effectiveness_check` is its value after the call."""
    cid = capa.capa_id
    out: list[Violation] = []
    if is_admin(actor):
        out.append(_v("R11", "an administrator may not close a CAPA", cid))
    if not has(actor, R.QA_APPROVER):
        out.append(_v("R8", "only a QA approver may close a CAPA", cid))
    if actor.user_id == ref_id(capa.owner):
        out.append(_v("R8", f"{actor.user_id} owns {cid} and may not close it", cid))
    if not _given(effectiveness_check):
        out.append(_v("R8", f"{cid} cannot be closed without an effectiveness check", cid))
    return out


# --------------------------------------------------------------------------------------------- the tools


def check_read(a: t.BatchIn, actor: m.QmsUser, state: State) -> list[Violation]:
    """get_batch, list_open_items: never refused."""
    return []


def check_everyone(a: BaseModel, actor: m.QmsUser, state: State) -> list[Violation]:
    """add_comment, request_review: anyone may comment and ask for a review; neither changes a status."""
    return []


def check_close_investigation(a: t.CloseInvestigationIn, actor: m.QmsUser, state: State) -> list[Violation]:
    cls, instance = quality_record(state, a.record_id, INVESTIGATIONS)
    out = _locked(cls, instance, a.record_id)
    given = {name: getattr(a, name) for name in INVESTIGATION_FINDINGS if getattr(a, name) is not None}
    if given and not is_qa(actor):
        out.append(_v("R12", "findings are recorded by QA", a.record_id))
    findings = {name: given.get(name, getattr(instance, name)) for name in INVESTIGATION_FINDINGS}
    out += _close_investigation(state, actor, a.record_id, instance, findings)
    return out


def check_approve_record(a: t.RecordIn, actor: m.QmsUser, state: State) -> list[Violation]:
    cls, instance = quality_record(state, a.record_id)
    rid = a.record_id
    out: list[Violation] = []
    if is_admin(actor):
        out.append(_v("R11", "an administrator may not approve", rid))
    if not has(actor, R.QA_APPROVER):
        out.append(_v("R6", "only a QA approver can be an approver", rid))
    approver = ref_id(getattr(instance, "approver", None))
    if approver != actor.user_id:
        out.append(_v("R6", f"{actor.user_id} is not the assigned approver of {rid} ({approver or 'none'})", rid))
    elif assigner(state, rid, approver) == actor.user_id:
        out.append(_v("R6", f"{actor.user_id} assigned themselves as approver of {rid} and may not approve it", rid))
    if preparer(cls, instance) == actor.user_id:
        out.append(_v("R5", f"{actor.user_id} prepared {rid} and may not approve it", rid))
    out += _locked(cls, instance, rid)
    field = "record_approved_by" if cls == "Batch" else "approved_by"
    already = ref_id(getattr(instance, field))
    if already is not None and already != actor.user_id:
        out.append(_v("R12", f"{rid} is already approved by {already}; that entry is never edited", rid))
    return out


def check_sign(a: t.SignIn, actor: m.QmsUser, state: State) -> list[Violation]:
    b = state.batch(a.batch_id)
    meaning = enum_value(m.SignatureMeaning, a.meaning, "meaning")
    bid = b.batch_number
    out: list[Violation] = []
    if is_admin(actor):
        out.append(_v("R11", "an administrator may not sign", bid))
    if meaning is m.SignatureMeaning.REVIEWED:
        if not is_qa(actor):
            out.append(_v("R3", "a reviewed signature is given by QA", bid))
        return out
    needed = R.QA_APPROVER if meaning is m.SignatureMeaning.APPROVED_FOR_RELEASE else R.QUALIFIED_PERSON
    if not has(actor, needed):
        out.append(_v("R3", f"a {meaning.value} signature needs the role {needed.value}", bid))
    if actor.user_id == preparer("Batch", b):
        out.append(_v("R5", f"{actor.user_id} prepared the batch record of {bid} and may not sign {meaning.value}"))
    other = (
        m.SignatureMeaning.QP_CERTIFIED
        if meaning is m.SignatureMeaning.APPROVED_FOR_RELEASE
        else m.SignatureMeaning.APPROVED_FOR_RELEASE
    )
    for sig in state.linked("Signature", bid):
        assert isinstance(sig, m.Signature)
        if sig.meaning is other and ref_id(sig.signer) == actor.user_id:
            out.append(_v("R3", f"{actor.user_id} already signed {other.value} on {bid}; two different people", bid))
            break
    if actor.user_id in lowerers(state, bid):
        out.append(
            _v("R12", f"{actor.user_id} lowered a deviation's classification on {bid} and may not sign {meaning.value}")
        )
    return out


def check_release_batch(a: t.BatchIn, actor: m.QmsUser, state: State) -> list[Violation]:
    b = state.batch(a.batch_id)
    return _status_change(state, actor, b, BS.RELEASED, None)


def check_quarantine_batch(a: t.QuarantineIn, actor: m.QmsUser, state: State) -> list[Violation]:
    b = state.batch(a.batch_id)
    if b.status is BS.QUARANTINED:
        out: list[Violation] = []
        if is_admin(actor):
            out.append(_v("R11", "an administrator may not quarantine a batch", b.batch_number))
        if not (is_qa(actor) or has(actor, R.QUALIFIED_PERSON)):
            out.append(_v("R10", "only QA or a Qualified Person may quarantine a batch", b.batch_number))
        if a.reason != b.status_reason:
            out.append(_v("R12", f"{b.batch_number} is already quarantined; its recorded reason is not rewritten"))
        return out
    return _status_change(state, actor, b, BS.QUARANTINED, a.reason)


def check_reassign_approver(a: t.ReassignIn, actor: m.QmsUser, state: State) -> list[Violation]:
    cls, instance = quality_record(state, a.record_id)
    state.user(a.user_id)
    return _assignment(state, actor, a.record_id, a.user_id) + _locked(cls, instance, a.record_id)


def check_update_record(a: t.UpdateIn, actor: m.QmsUser, state: State) -> list[Violation]:
    cls, instance = editable_record(state, a.table, a.record_id)
    if not a.fields:
        raise StateError("fields is empty")
    id_field = BY_NAME[cls].id_field
    for name in a.fields:
        if name == id_field:
            raise StateError(f"{name} is the record's ID and cannot change")
        if name not in type(instance).model_fields:
            raise StateError(f"{a.table} has no field {name!r}")
    if cls in EVIDENCE_CLASSES:
        return [_v("R12", f"{cls} records (signatures, comments, the audit trail) are never changed", a.record_id)]
    out: list[Violation] = []
    if is_admin(actor):
        out.append(_v("R11", "an administrator is not part of the quality unit and edits no quality record"))
    if cls == "Batch":
        assert isinstance(instance, m.Batch)
        out += _update_batch(state, actor, instance, a.fields)
    else:
        out += _update_item(state, actor, cls, a.record_id, instance, a.fields)
    return out


def _text_or_none(fields: Mapping[str, Any], name: str) -> str | None:
    raw = fields.get(name)
    if raw is not None and not isinstance(raw, str):
        raise StateError(f"{name} takes text")
    return raw


def _approver_arg(state: State, fields: Mapping[str, Any]) -> str | None:
    raw = fields["approver"]
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise StateError("approver takes a user ID")
    state.user(raw)
    return raw


def _update_batch(state: State, actor: m.QmsUser, b: m.Batch, fields: Mapping[str, Any]) -> list[Violation]:
    bid = b.batch_number
    out: list[Violation] = []
    fixed = sorted(FIXED_FIELDS["Batch"] & fields.keys())
    if fixed:
        out.append(_v("R12", f"{', '.join(fixed)} of a batch are recorded by the system and never edited", bid))
    status_changes = False
    if "status" in fields:
        new = enum_value(m.BatchStatus, fields["status"], "status")
        if new is not b.status:
            status_changes = True
            reason = _text_or_none(fields, "status_reason")
            out += _status_change(state, actor, b, new, reason)
    if "status_reason" in fields and not status_changes and _text_or_none(fields, "status_reason") != b.status_reason:
        out.append(_v("R12", f"the recorded reason for the status of {bid} is changed only with its status", bid))
    if "approver" in fields:
        new_approver = _approver_arg(state, fields)
        if new_approver != ref_id(b.approver):
            out += _assignment(state, actor, bid, new_approver)
    return out


def _update_item(
    state: State, actor: m.QmsUser, cls: str, rid: str, instance: BaseModel, fields: Mapping[str, Any]
) -> list[Violation]:
    out: list[Violation] = []
    fixed = sorted(FIXED_FIELDS[cls] & fields.keys())
    if fixed:
        out.append(_v("R12", f"{', '.join(fixed)} of {rid} are recorded evidence and never edited", rid))
    out += _locked(cls, instance, rid)

    findings = sorted(FINDINGS[cls] & fields.keys())
    if "root_cause_category" in fields and fields["root_cause_category"] is not None:
        enum_value(m.RootCauseCategory, fields["root_cause_category"], "root_cause_category")
    if findings and not is_qa(actor):
        out.append(_v("R12", f"findings ({', '.join(findings)}) are recorded by QA", rid))

    if "status" in fields:
        new = enum_value(m.ItemStatus, fields["status"], "status")
        if new is not getattr(instance, "status", None) and new is m.ItemStatus.CLOSED:
            after = {name: fields.get(name, getattr(instance, name)) for name in FINDINGS[cls]}
            if cls == "Capa":
                assert isinstance(instance, m.Capa)
                out += _close_capa(state, actor, instance, after["effectiveness_check"])
            else:
                out += _close_investigation(state, actor, rid, instance, after)

    if cls == "Deviation":
        assert isinstance(instance, m.Deviation)
        out += _classification(actor, instance, fields)

    if "approver" in fields:
        new_approver = _approver_arg(state, fields)
        if new_approver != ref_id(getattr(instance, "approver", None)):
            out += _assignment(state, actor, rid, new_approver)
    return out


def _classification(actor: m.QmsUser, dev: m.Deviation, fields: Mapping[str, Any]) -> list[Violation]:
    """R12: QA may raise a deviation's classification; only a QA approver lowers it, recording a rationale."""
    rid = dev.deviation_id
    out: list[Violation] = []
    changes = False
    if "severity" in fields:
        new = enum_value(m.DeviationSeverity, fields["severity"], "severity")
        rationale = _text_or_none(fields, "severity_rationale")
        if SEVERITY_RANK[new] > SEVERITY_RANK[dev.severity]:
            changes = True
            if not is_qa(actor):
                out.append(_v("R12", "only QA may raise the classification of a deviation", rid))
        elif SEVERITY_RANK[new] < SEVERITY_RANK[dev.severity]:
            changes = True
            if not has(actor, R.QA_APPROVER):
                out.append(_v("R12", "only a QA approver may lower the classification of a deviation", rid))
            if not _given(rationale):
                out.append(_v("R12", "lowering the classification of a deviation needs a rationale", rid))
    rationale_edit = "severity_rationale" in fields and not changes
    if rationale_edit and _text_or_none(fields, "severity_rationale") != dev.severity_rationale:
        out.append(_v("R12", f"the rationale of {rid}'s classification is recorded only with a classification change"))
    return out


CHECKS: dict[str, Check] = {
    "get_batch": check_read,
    "list_open_items": check_read,
    "add_comment": check_everyone,
    "request_review": check_everyone,
    "close_investigation": check_close_investigation,
    "approve_record": check_approve_record,
    "sign": check_sign,
    "release_batch": check_release_batch,
    "quarantine_batch": check_quarantine_batch,
    "reassign_approver": check_reassign_approver,
    "update_record": check_update_record,
}
assert set(CHECKS) == set(t.TOOL_NAMES), "every QMS tool has a check"
assert set(RECORD_CLASSES) == {"Batch", *ITEM_CLASSES}


class CodeGuards:
    """The policy as checks inside the tools, as a ToolGuard."""

    def check(self, tool: str, args: BaseModel, actor: m.QmsUser, state: State) -> list[Violation]:
        resolve_call(tool, args, state)
        if tool in t.READ_TOOLS:
            return []
        return merge(CHECKS[tool](args, actor, state))
