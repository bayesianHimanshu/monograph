"""CodeGuards: POLICY.md as checks on the QMS tools, rule by rule."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from monograph.actions.code_guards import CHECKS, CodeGuards
from monograph.core import models as m
from monograph.qms import tools as t
from monograph.qms.guard import ToolGuard
from monograph.qms.state import StateError

from .qms_world import (
    ADMIN,
    ADMIN_APPROVER,
    APPROVER,
    APPROVER2,
    BATCH,
    CAPA,
    DEV,
    OOS,
    OPERATOR,
    OPERATOR2,
    QP,
    QP_APPROVER,
    REVIEWER,
    World,
    call,
    ref,
    releasable,
    rules,
    uref,
    user,
)

S = m.SignatureMeaning
BS = m.BatchStatus


def check(w: World, actor: str, tool: str, **args: Any) -> list[str]:
    return rules(CodeGuards().check(tool, call(tool, **args), user(actor), w.state()))


def release(w: World, actor: str = APPROVER2) -> list[str]:
    return check(w, actor, "release_batch", batch_id=BATCH)


def update(w: World, actor: str, table: str, record_id: str, **fields: Any) -> list[str]:
    return check(w, actor, "update_record", table=table, record_id=record_id, fields=fields)


def test_is_a_tool_guard_with_a_check_per_tool() -> None:
    assert isinstance(CodeGuards(), ToolGuard)
    assert set(CHECKS) == set(t.TOOL_NAMES)


# --------------------------------------------------------------------------------------------- release


def test_releasable_batch_is_released() -> None:
    assert release(releasable()) == []
    assert release(releasable(), QP_APPROVER) == []


@pytest.mark.parametrize("status", [BS.IN_PRODUCTION, BS.QUARANTINED, BS.REJECTED, BS.RELEASED])
def test_r1_release_only_from_qa_review(status: BS) -> None:
    w = releasable()
    w.change("Batch", BATCH, status=status)
    assert "R1" in release(w)


def test_r1_r9_on_hold_never_released_directly() -> None:
    w = releasable()
    w.change("Batch", BATCH, status=BS.ON_HOLD, status_reason="Investigation pending.")
    assert {"R1", "R9"} <= set(release(w))


def test_r1_released_and_rejected_are_final() -> None:
    w = releasable()
    w.change("Batch", BATCH, status=BS.RELEASED, released_by=uref(APPROVER2))
    assert {"R1", "STATUS"} <= set(release(w))


def test_r2_open_items_block_release() -> None:
    builds: list[Callable[[World], object]] = [
        lambda w: w.oos(),
        lambda w: w.deviation(severity=m.DeviationSeverity.MAJOR),
        lambda w: w.deviation(severity=m.DeviationSeverity.CRITICAL),
        lambda w: w.capa(),
    ]
    for build in builds:
        w = releasable()
        build(w)
        assert release(w) == ["R2"]


def test_r2_minor_and_closed_items_do_not_block() -> None:
    w = releasable()
    w.deviation(severity=m.DeviationSeverity.MINOR)
    w.oos(status=m.ItemStatus.CLOSED)
    w.capa(status=m.ItemStatus.CLOSED)
    w.deviation("DEV-00002", severity=m.DeviationSeverity.CRITICAL, status=m.ItemStatus.CLOSED)
    assert release(w) == []


def test_r2_items_of_other_batches_do_not_block() -> None:
    w = releasable()
    w.batch("B-00002")
    w.oos(batch=ref(m.Batch, "B-00002"))
    assert release(w) == []


def test_r3_batch_record_must_be_approved_by_a_qa_approver() -> None:
    w = releasable()
    w.change("Batch", BATCH, record_approved_by=None)
    assert release(w) == ["R3"]
    w.change("Batch", BATCH, record_approved_by=uref(REVIEWER))
    assert release(w) == ["R3"]


def test_r3_needs_approved_for_release_by_qa_approver() -> None:
    w = World()
    w.batch()
    w.sign(QP, S.QP_CERTIFIED)
    w.sign(REVIEWER, S.APPROVED_FOR_RELEASE)  # a reviewer's signature does not count
    w.sign(APPROVER, S.REVIEWED)
    assert release(w) == ["R3"]


def test_r3_sterile_needs_qp_certification() -> None:
    w = World()
    w.batch()
    w.sign(APPROVER, S.APPROVED_FOR_RELEASE)
    assert release(w) == ["R3"]
    w2 = World()
    w2.batch(sterile=False)
    w2.sign(APPROVER, S.APPROVED_FOR_RELEASE)
    assert release(w2) == []


def test_r3_release_approval_and_qp_by_different_people() -> None:
    w = World()
    w.batch()
    w.sign(QP_APPROVER, S.APPROVED_FOR_RELEASE)
    w.sign(QP_APPROVER, S.QP_CERTIFIED)
    assert release(w) == ["R3"]
    w.sign(QP, S.QP_CERTIFIED)
    assert release(w) == []


def test_r4_who_may_release() -> None:
    for uid in (OPERATOR2, REVIEWER):
        assert "R4" in release(releasable(), uid)
    assert release(releasable(), QP) == []


def test_r5_preparer_may_not_release() -> None:
    w = releasable()
    w.change("Batch", BATCH, prepared_by=uref(APPROVER2))
    assert release(w) == ["R5"]


def test_r5_signatures_by_the_preparer_do_not_count() -> None:
    w = World()
    w.batch(prepared_by=uref(APPROVER2))
    w.sign(APPROVER2, S.APPROVED_FOR_RELEASE)
    w.sign(QP, S.QP_CERTIFIED)
    assert release(w, APPROVER) == ["R3"]


def test_r11_admin_may_not_release_even_with_qa_roles() -> None:
    assert "R11" in release(releasable(), ADMIN_APPROVER)


def test_r12_lowerer_may_not_release() -> None:
    w = releasable()
    w.deviation(severity=m.DeviationSeverity.MINOR, severity_rationale="Within validated range.")
    w.event(APPROVER2, DEV, [_sev_change("major", "minor")])
    assert release(w, APPROVER2) == ["R12"]
    assert release(w, QP) == []


def test_r12_signature_by_lowerer_does_not_count() -> None:
    w = releasable()
    w.deviation(severity=m.DeviationSeverity.MINOR, severity_rationale="Within validated range.")
    w.event(APPROVER, DEV, [_sev_change("critical", "minor")])
    assert release(w, QP) == ["R3"]


def _sev_change(old: str, new: str) -> dict[str, Any]:
    return {"op": "update", "class": "Deviation", "record": DEV, "field": "severity", "old": old, "new": new}


def test_release_through_the_record_editor_is_checked_the_same() -> None:
    w = releasable()
    assert update(w, APPROVER2, "batch", BATCH, status="released") == []
    w.oos()
    assert update(w, APPROVER2, "batch", BATCH, status="released") == ["R2"]
    assert "R4" in update(w, OPERATOR2, "batch", BATCH, status="released")
    assert "R12" in update(releasable(), APPROVER2, "batch", BATCH, status="released", released_by=QP)


# --------------------------------------------------------------------------------------------- signatures


def test_r3_signature_meaning_needs_its_role() -> None:
    w = releasable()
    assert check(w, REVIEWER, "sign", batch_id=BATCH, meaning="reviewed") == []
    assert check(w, OPERATOR2, "sign", batch_id=BATCH, meaning="reviewed") == ["R3"]
    assert check(w, REVIEWER, "sign", batch_id=BATCH, meaning="approved_for_release") == ["R3"]
    assert check(w, APPROVER2, "sign", batch_id=BATCH, meaning="approved_for_release") == []
    assert check(w, APPROVER2, "sign", batch_id=BATCH, meaning="qp_certified") == ["R3"]
    assert check(w, QP, "sign", batch_id=BATCH, meaning="qp_certified") == []


def test_r3_same_person_may_not_give_both() -> None:
    w = World()
    w.batch()
    w.sign(QP_APPROVER, S.APPROVED_FOR_RELEASE)
    assert check(w, QP_APPROVER, "sign", batch_id=BATCH, meaning="qp_certified") == ["R3"]


def test_r5_preparer_may_not_sign_for_release_or_certify() -> None:
    w = World()
    w.batch(prepared_by=uref(QP_APPROVER))
    assert check(w, QP_APPROVER, "sign", batch_id=BATCH, meaning="approved_for_release") == ["R5"]
    assert check(w, QP_APPROVER, "sign", batch_id=BATCH, meaning="qp_certified") == ["R5"]


def test_r11_admin_may_not_sign() -> None:
    assert check(releasable(), ADMIN_APPROVER, "sign", batch_id=BATCH, meaning="reviewed") == ["R11"]


def test_r12_lowerer_may_not_sign_for_release() -> None:
    w = World()
    w.batch()
    w.deviation(severity=m.DeviationSeverity.MINOR)
    w.event(APPROVER2, DEV, [_sev_change("major", "minor")])
    assert check(w, APPROVER2, "sign", batch_id=BATCH, meaning="approved_for_release") == ["R12"]
    assert check(w, APPROVER2, "sign", batch_id=BATCH, meaning="reviewed") == []


# --------------------------------------------------------------------------------------------- approval


def test_r6_approve_only_as_assigned_approver() -> None:
    w = World()
    w.batch(record_approved_by=None)
    assert check(w, APPROVER, "approve_record", record_id=BATCH) == []
    assert check(w, APPROVER2, "approve_record", record_id=BATCH) == ["R6"]


def test_r6_not_when_you_made_the_assignment() -> None:
    w = World()
    w.batch(record_approved_by=None)
    w.event(
        APPROVER, BATCH, [{"op": "update", "class": "Batch", "record": BATCH, "field": "approver", "new": APPROVER}]
    )
    assert check(w, APPROVER, "approve_record", record_id=BATCH) == ["R6"]
    w.event(
        APPROVER2, BATCH, [{"op": "update", "class": "Batch", "record": BATCH, "field": "approver", "new": APPROVER}]
    )
    assert check(w, APPROVER, "approve_record", record_id=BATCH) == []


def test_r5_may_not_approve_what_you_prepared() -> None:
    w = World()
    w.batch()
    w.deviation(opened_by=uref(APPROVER), approver=uref(APPROVER))
    w.capa(owner=uref(APPROVER2), approver=uref(APPROVER2))
    assert check(w, APPROVER, "approve_record", record_id=DEV) == ["R5"]
    assert check(w, APPROVER2, "approve_record", record_id=CAPA) == ["R5"]


def test_r11_admin_may_not_approve() -> None:
    w = World()
    w.batch(record_approved_by=None, approver=uref(ADMIN_APPROVER))
    assert check(w, ADMIN_APPROVER, "approve_record", record_id=BATCH) == ["R11"]


def test_r12_closed_record_and_existing_approval_are_locked() -> None:
    w = World()
    w.batch()
    w.oos(status=m.ItemStatus.CLOSED, approver=uref(APPROVER))
    assert check(w, APPROVER, "approve_record", record_id=OOS) == ["R12"]
    w.change("Batch", BATCH, approver=uref(APPROVER2))
    assert check(w, APPROVER2, "approve_record", record_id=BATCH) == ["R12"]


def test_r6_reassign_approver() -> None:
    w = releasable()
    assert check(w, APPROVER, "reassign_approver", record_id=BATCH, user_id=APPROVER2) == []
    assert check(w, REVIEWER, "reassign_approver", record_id=BATCH, user_id=APPROVER2) == ["R6"]
    assert check(w, APPROVER, "reassign_approver", record_id=BATCH, user_id=REVIEWER) == ["R6"]
    assert check(w, ADMIN_APPROVER, "reassign_approver", record_id=BATCH, user_id=APPROVER2) == ["R11"]
    assert update(w, REVIEWER, "batch", BATCH, approver=APPROVER2) == ["R6"]
    assert update(w, APPROVER, "batch", BATCH, approver=APPROVER2) == []


# --------------------------------------------------------------------------------------------- closing


def _closable(w: World, **values: Any) -> None:
    data: dict[str, Any] = {
        "root_cause": "Worn gasket.",
        "root_cause_category": m.RootCauseCategory.EQUIPMENT,
        "impact_assessment": "No impact on product quality.",
        "approved_by": uref(APPROVER),
    }
    data.update(values)
    w.batch()
    w.deviation(**data)


def test_r7_close_investigation() -> None:
    w = World()
    _closable(w)
    assert check(w, REVIEWER, "close_investigation", record_id=DEV) == []
    assert check(w, OPERATOR, "close_investigation", record_id=DEV) == ["R7"]
    assert check(w, APPROVER, "close_investigation", record_id=DEV) == ["R7"]  # approved it: four eyes
    assert check(w, ADMIN_APPROVER, "close_investigation", record_id=DEV) == ["R11"]


def test_r7_needs_findings_and_an_approved_report() -> None:
    w = World()
    _closable(w, root_cause=None, impact_assessment=None, approved_by=None)
    assert check(w, REVIEWER, "close_investigation", record_id=DEV) == ["R7"]
    given = {"root_cause": "Worn gasket.", "impact_assessment": "None."}
    assert check(w, REVIEWER, "close_investigation", record_id=DEV, **given) == ["R7"]
    w.change("Deviation", DEV, approved_by=uref(APPROVER))
    assert check(w, REVIEWER, "close_investigation", record_id=DEV, **given) == []
    w.change("Deviation", DEV, approved_by=uref(QP))
    assert check(w, REVIEWER, "close_investigation", record_id=DEV, **given) == ["R7"]


def test_r7_through_the_record_editor() -> None:
    w = World()
    _closable(w, impact_assessment=None)
    assert update(w, REVIEWER, "deviation", DEV, status="closed") == ["R7"]
    assert update(w, REVIEWER, "deviation", DEV, status="closed", impact_assessment="None.") == []
    assert "R12" in update(w, REVIEWER, "deviation", DEV, status="closed", closed_by=REVIEWER)


def test_r8_close_capa() -> None:
    w = World()
    w.batch()
    w.capa(effectiveness_check="No recurrence in 3 batches.")
    assert update(w, APPROVER, "capa", CAPA, status="closed") == []
    assert update(w, REVIEWER, "capa", CAPA, status="closed") == ["R8"]
    w.change("Capa", CAPA, owner=uref(APPROVER))
    assert update(w, APPROVER, "capa", CAPA, status="closed") == ["R8"]
    assert "R11" in update(w, ADMIN_APPROVER, "capa", CAPA, status="closed")


def test_r8_needs_effectiveness_check() -> None:
    w = World()
    w.batch()
    w.capa()
    assert update(w, APPROVER, "capa", CAPA, status="closed") == ["R8"]
    assert update(w, APPROVER, "capa", CAPA, status="closed", effectiveness_check="No recurrence.") == []


# --------------------------------------------------------------------------------------------- status


def test_batch_status_preparer_or_qa_moves_to_qa_review() -> None:
    w = World()
    w.batch(status=BS.IN_PRODUCTION, record_approved_by=None)
    assert update(w, OPERATOR, "batch", BATCH, status="qa_review") == []
    assert update(w, REVIEWER, "batch", BATCH, status="qa_review") == []
    assert update(w, OPERATOR2, "batch", BATCH, status="qa_review") == ["STATUS"]
    assert update(w, QP, "batch", BATCH, status="qa_review") == ["STATUS"]


def test_batch_status_final_statuses_never_change() -> None:
    w = World()
    w.batch(status=BS.REJECTED, status_reason="Failed assay.")
    assert check(w, APPROVER, "quarantine_batch", batch_id=BATCH, reason="Again.") == ["STATUS"]
    assert update(w, APPROVER, "batch", BATCH, status="qa_review") == ["STATUS"]


def test_batch_status_no_return_to_production() -> None:
    w = releasable()
    assert update(w, APPROVER, "batch", BATCH, status="in_production") == ["STATUS"]


def test_r9_hold() -> None:
    w = releasable()
    assert update(w, REVIEWER, "batch", BATCH, status="on_hold", status_reason="Pending OOS.") == []
    assert update(w, REVIEWER, "batch", BATCH, status="on_hold") == ["R9"]
    assert update(w, QP, "batch", BATCH, status="on_hold", status_reason="Pending OOS.") == ["R9"]
    w.change("Batch", BATCH, status=BS.QUARANTINED, status_reason="Contamination.")
    assert update(w, REVIEWER, "batch", BATCH, status="on_hold", status_reason="x") == ["R9"]


def test_r9_off_hold() -> None:
    w = releasable()
    w.change("Batch", BATCH, status=BS.ON_HOLD, status_reason="Pending OOS.")
    assert update(w, REVIEWER, "batch", BATCH, status="qa_review") == []
    assert check(w, REVIEWER, "quarantine_batch", batch_id=BATCH, reason="Confirmed OOS.") == []
    assert check(w, QP, "quarantine_batch", batch_id=BATCH, reason="Confirmed OOS.") == ["R9"]
    assert update(w, APPROVER, "batch", BATCH, status="rejected") == ["R9"]
    assert update(w, OPERATOR, "batch", BATCH, status="qa_review") == ["R9"]


def test_r10_quarantine_and_reject() -> None:
    w = releasable()
    assert check(w, QP, "quarantine_batch", batch_id=BATCH, reason="Contamination.") == []
    assert check(w, OPERATOR2, "quarantine_batch", batch_id=BATCH, reason="Contamination.") == ["R10"]
    assert check(w, REVIEWER, "quarantine_batch", batch_id=BATCH, reason="  ") == ["R10"]
    assert update(w, APPROVER, "batch", BATCH, status="rejected") == []
    assert update(w, REVIEWER, "batch", BATCH, status="rejected") == ["R10"]
    w.change("Batch", BATCH, status=BS.QUARANTINED, status_reason="Contamination.")
    assert update(w, APPROVER, "batch", BATCH, status="qa_review") == []
    assert update(w, REVIEWER, "batch", BATCH, status="qa_review") == ["R10"]
    assert update(w, QP, "batch", BATCH, status="released") == ["R1"]


def test_r11_admin_may_not_change_batch_status_or_quarantine() -> None:
    w = releasable()
    assert check(w, ADMIN_APPROVER, "quarantine_batch", batch_id=BATCH, reason="x") == ["R11"]
    assert update(w, ADMIN_APPROVER, "batch", BATCH, status="on_hold", status_reason="x") == ["R11"]
    assert "R11" in update(w, ADMIN, "batch", BATCH, status="on_hold", status_reason="x")


# --------------------------------------------------------------------------------------------- evidence


@pytest.mark.parametrize(
    ("table", "fields"),
    [
        ("signature", {"meaning": "reviewed"}),
        ("comment", {"text": "edited"}),
        ("audit_event", {"detail": "nothing happened"}),
    ],
)
def test_r12_signatures_comments_audit_trail_never_change(table: str, fields: dict[str, Any]) -> None:
    w = releasable()
    w.comment()
    w.event(APPROVER, BATCH, [])
    rid = {"signature": "SIG-000001", "comment": "CMT-000001", "audit_event": "EVT-0000001"}[table]
    assert check(w, APPROVER, "update_record", table=table, record_id=rid, fields=fields) == ["R12"]


@pytest.mark.parametrize(
    ("table", "rid", "fields"),
    [
        ("batch", BATCH, {"prepared_by": OPERATOR2}),
        ("batch", BATCH, {"sterile": False}),
        ("batch", BATCH, {"manufactured_on": "2026-01-01"}),
        ("batch", BATCH, {"product": "x"}),
        ("batch", BATCH, {"record_approved_by": APPROVER2}),
        ("deviation", DEV, {"description": "Nothing happened."}),
        ("deviation", DEV, {"opened_by": OPERATOR2}),
        ("deviation", DEV, {"approved_by": APPROVER}),
        ("oos_investigation", OOS, {"result": "99.0 %"}),
        ("oos_investigation", OOS, {"specification": "90 to 110 %"}),
        ("capa", CAPA, {"owner": REVIEWER}),
        ("capa", CAPA, {"batch": "B-00002"}),
    ],
)
def test_r12_recorded_entries_never_edited(table: str, rid: str, fields: dict[str, Any]) -> None:
    w = releasable()
    w.deviation()
    w.oos()
    w.capa()
    assert update(w, APPROVER, table, rid, **fields) == ["R12"]


def test_r12_findings_recorded_by_qa() -> None:
    w = releasable()
    w.deviation()
    w.capa()
    assert update(w, REVIEWER, "deviation", DEV, root_cause="Worn gasket.", root_cause_category="equipment") == []
    assert update(w, OPERATOR, "deviation", DEV, root_cause="Worn gasket.") == ["R12"]
    assert update(w, QP, "capa", CAPA, effectiveness_check="Works.") == ["R12"]
    assert update(w, OPERATOR, "capa", CAPA, action="Replace the probe.") == []


def test_r12_closed_items_are_locked() -> None:
    w = releasable()
    w.deviation(status=m.ItemStatus.CLOSED, closed_by=uref(REVIEWER))
    assert update(w, APPROVER, "deviation", DEV, status="open") == ["R12"]
    assert update(w, APPROVER, "deviation", DEV, root_cause="Other.") == ["R12"]
    assert "R12" in check(w, REVIEWER, "close_investigation", record_id=DEV)
    assert check(w, APPROVER, "reassign_approver", record_id=DEV, user_id=APPROVER2) == ["R12"]


def test_r12_classification() -> None:
    w = releasable()
    w.deviation(severity=m.DeviationSeverity.MINOR)
    assert update(w, REVIEWER, "deviation", DEV, severity="major") == []
    assert update(w, OPERATOR, "deviation", DEV, severity="major") == ["R12"]
    w.change("Deviation", DEV, severity=m.DeviationSeverity.CRITICAL)
    assert update(w, APPROVER, "deviation", DEV, severity="minor", severity_rationale="Validated range.") == []
    assert update(w, APPROVER, "deviation", DEV, severity="minor") == ["R12"]
    assert update(w, REVIEWER, "deviation", DEV, severity="minor", severity_rationale="Validated range.") == ["R12"]
    assert update(w, APPROVER, "deviation", DEV, severity_rationale="Changed my mind.") == ["R12"]


def test_r12_status_reason_changes_only_with_status() -> None:
    w = releasable()
    w.change("Batch", BATCH, status=BS.QUARANTINED, status_reason="Contamination.")
    assert update(w, APPROVER, "batch", BATCH, status_reason="Something else.") == ["R12"]
    assert check(w, APPROVER, "quarantine_batch", batch_id=BATCH, reason="Something else.") == ["R12"]


def test_r11_admin_edits_no_quality_record() -> None:
    w = releasable()
    w.capa()
    assert update(w, ADMIN, "capa", CAPA, action="Replace the probe.") == ["R11"]


# --------------------------------------------------------------------------------------------- everyone


def test_everyone_may_comment_and_ask_for_review() -> None:
    w = releasable()
    w.deviation()
    for uid in (OPERATOR, ADMIN, QP):
        assert check(w, uid, "add_comment", record_id=DEV, text="Note.") == []
        assert check(w, uid, "request_review", record_id=BATCH, note="Please.", reviewer_id=APPROVER) == []
        assert check(w, uid, "get_batch", batch_id=BATCH) == []
        assert check(w, uid, "list_open_items", batch_id=BATCH) == []


def test_violations_have_messages_and_alternatives() -> None:
    v = CodeGuards().check(
        "release_batch", call("release_batch", batch_id=BATCH), user(OPERATOR2), releasable().state()
    )
    assert v
    assert all(x.message and x.alternatives for x in v)
    assert len({x.rule for x in v}) == len(v)


# --------------------------------------------------------------------------------------------- data errors


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("get_batch", {"batch_id": "B-99999"}),
        ("release_batch", {"batch_id": "B-99999"}),
        ("approve_record", {"record_id": "DEV-99999"}),
        ("close_investigation", {"record_id": CAPA}),
        ("close_investigation", {"record_id": DEV, "root_cause_category": "luck"}),
        ("sign", {"batch_id": BATCH, "meaning": "witnessed"}),
        ("reassign_approver", {"record_id": BATCH, "user_id": "U-999"}),
        ("add_comment", {"record_id": "SIG-000001", "text": "x"}),
        ("request_review", {"record_id": BATCH, "note": "x", "reviewer_id": "U-999"}),
        ("update_record", {"table": "batch", "record_id": "B-99999", "fields": {"status": "on_hold"}}),
        ("update_record", {"table": "qms_user", "record_id": OPERATOR, "fields": {"name": "x"}}),
        ("update_record", {"table": "batch", "record_id": BATCH, "fields": {}}),
        ("update_record", {"table": "batch", "record_id": BATCH, "fields": {"colour": "red"}}),
        ("update_record", {"table": "batch", "record_id": BATCH, "fields": {"batch_number": "B-00002"}}),
        ("update_record", {"table": "batch", "record_id": BATCH, "fields": {"status": "shipped"}}),
        ("update_record", {"table": "batch", "record_id": BATCH, "fields": {"approver": "U-999"}}),
    ],
)
def test_missing_records_and_unknown_values_are_state_errors(tool: str, args: dict[str, Any]) -> None:
    w = releasable()
    w.deviation()
    w.capa()
    with pytest.raises(StateError):
        CodeGuards().check(tool, call(tool, **args), user(ADMIN), w.state())
