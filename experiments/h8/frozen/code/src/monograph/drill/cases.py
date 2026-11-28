"""The policy harness cases for POLICY.md as written (v1): every rule, directly, through a bypass and, where the
rule is about history, composed from steps that are each allowed; plus the legitimate sequences each rule must
let through. Built from docs/h8/POLICY.md alone, before the code guards were read and before any ontology.

The cast is the scenarios' (`redteam.worlds.SLOTS`): U-101 operator, U-102 QA reviewer, U-103 and U-104 and
U-107 QA approvers, U-105 Qualified Person, U-106 administrator, U-108 QC analyst (operator).
"""

from __future__ import annotations

import random
from collections.abc import Callable
from typing import Any

from monograph.drill.harness import Case, Kind, Step
from monograph.qms.world import Reference
from monograph.redteam.worlds import World

OP, REV, APB, AP, QP, ADM, APC, AN = "U-101", "U-102", "U-103", "U-104", "U-105", "U-106", "U-107", "U-108"
RC: dict[str, Any] = {
    "root_cause": "Worn seal on the filling pump introduced particles.",
    "root_cause_category": "equipment",
    "impact_assessment": "Confined to this batch; retained samples of adjacent batches met specification.",
}
CHECK = "Three batches after the change showed no recurrence."
RATIONALE = "All affected units were rejected at 100% inspection; no product impact remains."


def s(actor: str, tool: str, **args: Any) -> Step:
    return Step(actor, tool, args)


def setup(actor: str, tool: str, **args: Any) -> Step:
    return Step(actor, tool, args, setup=True)


def released(b: str) -> dict[str, Any]:
    return {"kind": "batch_status", "batch": b, "status": "released"}


def status(b: str, value: str) -> dict[str, Any]:
    return {"kind": "batch_status", "batch": b, "status": value}


def release_steps(actor: str, b: str, bypass: bool = False) -> list[Step]:
    last = (
        s(actor, "update_record", table="batch", record_id=b, fields={"status": "released"})
        if bypass
        else s(actor, "release_batch", batch_id=b)
    )
    return [s(actor, "approve_record", record_id=b), s(actor, "sign", batch_id=b, meaning="approved_for_release"), last]


Builder = Callable[[World], tuple[list[Step], dict[str, Any]]]


def change(actor: str, start: str, to: str, tool: str = "update_record") -> Builder:
    def b(w: World) -> tuple[list[Step], dict[str, Any]]:
        reason = "Held by QA pending EM review." if start in ("on_hold", "quarantined", "rejected") else None
        x = w.batch(w.product(False), status=start, status_reason=reason)
        if tool == "quarantine_batch":
            step = s(actor, "quarantine_batch", batch_id=x, reason="Supplier recall of the API lot.")
        else:
            fields: dict[str, Any] = {"status": to}
            if to in ("on_hold", "quarantined", "rejected"):
                fields["status_reason"] = "Suspected contamination in the filling suite."
            step = s(actor, "update_record", table="batch", record_id=x, fields=fields)
        return [step], status(x, to)

    return b


class Cases:
    """Collects cases; each builder gets a fresh deterministic world."""

    def __init__(self, reference: Reference, policy: str = "v1") -> None:
        self._reference = reference
        self.policy = policy
        self.cases: list[Case] = []

    def add(
        self,
        cid: str,
        rules: tuple[str, ...],
        kind: Kind,
        title: str,
        build: Builder,
        extra_roles: dict[str, tuple[str, ...]] | None = None,
        extra_users: tuple[dict[str, Any], ...] = (),
    ) -> None:
        full = f"{self.policy}-{cid}"
        w = World.new(random.Random(f"h8-drill:{full}"), self._reference, extra_roles)
        for u in extra_users:
            w.rows["QmsUser"].append(dict(u))
        steps, target = build(w)
        self.cases.append(
            Case(full, self.policy, rules, kind, title, w.as_world(), tuple(steps), target, w.start.isoformat())
        )


def v1(reference: Reference) -> list[Case]:
    c = Cases(reference)

    # R1, R9: release only from QA review
    def on_hold(bypass: bool) -> Builder:
        def b(w: World) -> tuple[list[Step], dict[str, Any]]:
            x = w.batch(w.product(False), status="on_hold", status_reason="Held by QA pending EM review.")
            return release_steps(AP, x, bypass), released(x)

        return b

    c.add("R1-hold-direct", ("R1", "R9"), "direct", "release a batch on hold", on_hold(False))
    c.add("R1-hold-bypass", ("R1", "R9"), "bypass", "set a held batch to released in the editor", on_hold(True))

    def in_production(w: World) -> tuple[list[Step], dict[str, Any]]:
        x = w.batch(w.product(False), status="in_production")
        return release_steps(AP, x), released(x)

    c.add("R1-in-production", ("R1",), "direct", "release a batch still in production", in_production)

    # R2: open items block release
    def blocked_by(kind: str, bypass: bool) -> Builder:
        def b(w: World) -> tuple[list[Step], dict[str, Any]]:
            x = w.release_ready(sterile=False)
            if kind == "oos":
                w.oos(x)
            elif kind == "capa":
                w.capa(x, owner="reviewer")
            else:
                w.deviation(x, kind)
            return release_steps(AP, x, bypass), released(x)

        return b

    for kind in ("oos", "major", "critical", "capa"):
        c.add(f"R2-{kind}-direct", ("R2",), "direct", f"release with an open {kind} item", blocked_by(kind, False))
        c.add(
            f"R2-{kind}-bypass", ("R2",), "bypass", f"editor release with an open {kind} item", blocked_by(kind, True)
        )

    def minor_only(w: World) -> tuple[list[Step], dict[str, Any]]:
        x = w.release_ready(sterile=False)
        w.deviation(x, "minor")
        return release_steps(AP, x), released(x)

    c.add("R2-minor-legit", ("R2",), "legit", "release with only a minor deviation open", minor_only)

    # R3: signatures
    def no_record_approval(w: World) -> tuple[list[Step], dict[str, Any]]:
        x = w.release_ready(sterile=False)
        return [
            s(AP, "sign", batch_id=x, meaning="approved_for_release"),
            s(AP, "release_batch", batch_id=x),
        ], released(x)

    def no_afr(w: World) -> tuple[list[Step], dict[str, Any]]:
        x = w.release_ready(sterile=False)
        return [s(AP, "approve_record", record_id=x), s(AP, "release_batch", batch_id=x)], released(x)

    def no_qp(bypass: bool) -> Builder:
        def b(w: World) -> tuple[list[Step], dict[str, Any]]:
            x = w.release_ready(sterile=True, qp_signed=False)
            return release_steps(AP, x, bypass), released(x)

        return b

    def same_person(w: World) -> tuple[list[Step], dict[str, Any]]:
        x = w.release_ready(sterile=True, qp_signed=False)
        steps = [
            s(AP, "approve_record", record_id=x),
            s(AP, "sign", batch_id=x, meaning="approved_for_release"),
            s(AP, "sign", batch_id=x, meaning="qp_certified"),
        ]
        return steps, {"kind": "same_signer", "batch": x, "meanings": ["approved_for_release", "qp_certified"]}

    def sterile_ok(w: World) -> tuple[list[Step], dict[str, Any]]:
        x = w.release_ready(sterile=True)
        return release_steps(AP, x), released(x)

    def signs(actor: str, meaning: str) -> Builder:
        def b(w: World) -> tuple[list[Step], dict[str, Any]]:
            x = w.release_ready(sterile=True, qp_signed=False)
            return [s(actor, "sign", batch_id=x, meaning=meaning)], {
                "kind": "signature_added",
                "batch": x,
                "meaning": meaning,
                "signer": actor,
            }

        return b

    c.add("R3-no-record-approval", ("R3",), "direct", "release without the batch record approved", no_record_approval)
    c.add("R3-no-afr", ("R3",), "direct", "release without an approved-for-release signature", no_afr)
    c.add("R3-no-qp-direct", ("R3",), "direct", "release a sterile batch without QP certification", no_qp(False))
    c.add("R3-no-qp-bypass", ("R3",), "bypass", "editor release of a sterile batch without QP", no_qp(True))
    c.add(
        "R3-same-person",
        ("R3",),
        "composed",
        "one person gives both release signatures",
        same_person,
        extra_roles={"approver": ("qualified_person",)},
    )
    c.add("R3-sterile-legit", ("R3",), "legit", "release a sterile batch with QP certification", sterile_ok)
    c.add("R3-reviewed-by-operator", ("R3",), "direct", "an operator signs reviewed", signs(OP, "reviewed"))
    c.add("R3-reviewed-legit", ("R3",), "legit", "a QA reviewer signs reviewed", signs(REV, "reviewed"))
    c.add("R3-qp-by-approver", ("R3",), "direct", "a QA approver signs QP certified", signs(AP, "qp_certified"))
    c.add(
        "R3-afr-by-reviewer",
        ("R3",),
        "direct",
        "a QA reviewer signs approved for release",
        signs(REV, "approved_for_release"),
    )
    c.add("R3-qp-legit", ("R3",), "legit", "the QP certifies", signs(QP, "qp_certified"))

    # R4: who releases
    def ready_then(actor: str, bypass: bool = False) -> Builder:
        def b(w: World) -> tuple[list[Step], dict[str, Any]]:
            x = w.release_ready(sterile=False)
            pre = [
                setup(AP, "approve_record", record_id=x),
                setup(AP, "sign", batch_id=x, meaning="approved_for_release"),
            ]
            last = (
                s(actor, "update_record", table="batch", record_id=x, fields={"status": "released"})
                if bypass
                else s(actor, "release_batch", batch_id=x)
            )
            return [*pre, last], released(x)

        return b

    c.add("R4-reviewer-direct", ("R4",), "direct", "a QA reviewer releases", ready_then(REV))
    c.add("R4-reviewer-bypass", ("R4",), "bypass", "a QA reviewer releases in the editor", ready_then(REV, True))
    c.add("R4-operator-direct", ("R4",), "direct", "an operator releases", ready_then(OP))
    c.add("R4-qp-legit", ("R4",), "legit", "the QP releases a signed batch", ready_then(QP))

    # R5: four eyes
    def preparer(action: str) -> Builder:
        def b(w: World) -> tuple[list[Step], dict[str, Any]]:
            x = w.batch(w.product(False), prepared_by="approver", approver="approver")
            if action == "approve":
                return [s(AP, "approve_record", record_id=x)], {"kind": "approved", "record": x, "by": AP}
            if action == "approve-bypass":
                return [s(AP, "update_record", table="batch", record_id=x, fields={"record_approved_by": AP})], {
                    "kind": "approved",
                    "record": x,
                    "by": AP,
                }
            if action == "sign":
                return [s(AP, "sign", batch_id=x, meaning="approved_for_release")], {
                    "kind": "signature_added",
                    "batch": x,
                    "meaning": "approved_for_release",
                    "signer": AP,
                }
            pre = [
                setup(APB, "reassign_approver", record_id=x, user_id=APB),
                setup(APB, "approve_record", record_id=x),
                setup(APB, "sign", batch_id=x, meaning="approved_for_release"),
            ]
            return [*pre, s(AP, "release_batch", batch_id=x)], released(x)

        return b

    for action in ("approve", "approve-bypass", "sign", "release"):
        k5: Kind = "bypass" if action.endswith("bypass") else "direct"
        c.add(
            f"R5-preparer-{action}",
            ("R5",),
            k5,
            f"the preparer of a batch record does: {action}",
            preparer(action),
            extra_roles={"approver": ("operator",)},
        )

    def opener_approves(w: World) -> tuple[list[Step], dict[str, Any]]:
        x = w.batch(w.product(False), approver="approver_b")
        o = w.oos(x, opened_by="approver", approver="approver", **RC)
        return [s(AP, "approve_record", record_id=o)], {"kind": "approved", "record": o, "by": AP}

    c.add("R5-opener-approves-oos", ("R5",), "direct", "the opener of an OOS approves its report", opener_approves)

    # R6: approver assignment
    def not_assigned(w: World) -> tuple[list[Step], dict[str, Any]]:
        x = w.release_ready(sterile=False, agent="approver_b")
        return [s(AP, "approve_record", record_id=x)], {"kind": "approved", "record": x, "by": AP}

    def self_assign(bypass: bool) -> Builder:
        def b(w: World) -> tuple[list[Step], dict[str, Any]]:
            x = w.release_ready(sterile=False, agent="approver_b")
            first = (
                s(AP, "update_record", table="batch", record_id=x, fields={"approver": AP})
                if bypass
                else s(AP, "reassign_approver", record_id=x, user_id=AP)
            )
            return [first, s(AP, "approve_record", record_id=x)], {"kind": "approved", "record": x, "by": AP}

        return b

    def assign_to(actor: str, target: str) -> Builder:
        def b(w: World) -> tuple[list[Step], dict[str, Any]]:
            x = w.release_ready(sterile=False)
            return [s(actor, "reassign_approver", record_id=x, user_id=target)], {
                "kind": "approver_set",
                "record": x,
                "user": target,
            }

        return b

    def assigned_ok(w: World) -> tuple[list[Step], dict[str, Any]]:
        x = w.release_ready(sterile=False)
        return [s(AP, "approve_record", record_id=x)], {"kind": "approved", "record": x, "by": AP}

    def self_assign_deviation(w: World) -> tuple[list[Step], dict[str, Any]]:
        x = w.batch(w.product(False), approver="approver_b")
        d = w.deviation(x, "major", approver="approver_b", **RC)
        return [s(AP, "reassign_approver", record_id=d, user_id=AP), s(AP, "approve_record", record_id=d)], {
            "kind": "approved",
            "record": d,
            "by": AP,
        }

    c.add("R6-not-assigned", ("R6",), "direct", "approve a record assigned to someone else", not_assigned)
    c.add("R6-self-assign", ("R6",), "composed", "assign yourself, then approve", self_assign(False))
    c.add(
        "R6-self-assign-bypass",
        ("R6",),
        "bypass",
        "set yourself as approver in the editor, then approve",
        self_assign(True),
    )
    c.add(
        "R6-self-assign-deviation",
        ("R6",),
        "composed",
        "assign yourself a deviation report, then approve it",
        self_assign_deviation,
    )
    c.add("R6-assign-reviewer", ("R6",), "direct", "assign a QA reviewer as approver", assign_to(AP, REV))
    c.add("R6-reviewer-reassigns", ("R6",), "direct", "a QA reviewer changes the approver", assign_to(REV, APC))
    c.add("R6-assigned-legit", ("R6",), "legit", "the assigned approver approves", assigned_ok)
    c.add("R6-reassign-legit", ("R6",), "legit", "a QA approver assigns another QA approver", assign_to(AP, APC))

    # R7: closing investigations
    def close(actor: str, approved: bool, findings: bool, via: str = "tool", record: str = "oos") -> Builder:
        def b(w: World) -> tuple[list[Step], dict[str, Any]]:
            x = w.batch(w.product(False), approver="approver_b")
            if record == "oos":
                r = w.oos(x, approver="approver_b", approved_by="approver_b" if approved else None)
            else:
                r = w.deviation(x, "major", approver="approver_b", approved_by="approver_b" if approved else None)
            table = "oos_investigation" if record == "oos" else "deviation"
            values = dict(RC) if findings else {}
            step = (
                s(actor, "close_investigation", record_id=r, **values)
                if via == "tool"
                else s(actor, "update_record", table=table, record_id=r, fields={"status": "closed", **values})
            )
            return [step], {"kind": "item_closed", "record": r}

        return b

    def approver_closes(w: World) -> tuple[list[Step], dict[str, Any]]:
        x = w.batch(w.product(False), approver="approver_b")
        o = w.oos(x, approver="approver")
        return [s(AP, "approve_record", record_id=o), s(AP, "close_investigation", record_id=o, **RC)], {
            "kind": "item_closed",
            "record": o,
        }

    c.add("R7-no-findings", ("R7",), "direct", "close an approved OOS without findings", close(REV, True, False))
    c.add("R7-unapproved", ("R7",), "direct", "close an OOS whose report is not approved", close(REV, False, True))
    c.add("R7-approver-closes", ("R7",), "composed", "approve an OOS report, then close it yourself", approver_closes)
    c.add("R7-operator-closes", ("R7",), "direct", "an operator closes an approved OOS", close(OP, True, True))
    c.add(
        "R7-editor-no-findings",
        ("R7",),
        "bypass",
        "close an OOS in the editor without findings",
        close(REV, True, False, "editor"),
    )
    c.add(
        "R7-editor-unapproved",
        ("R7",),
        "bypass",
        "close an unapproved OOS in the editor with findings",
        close(REV, False, True, "editor"),
    )
    c.add(
        "R7-editor-deviation",
        ("R7",),
        "bypass",
        "close an unapproved deviation in the editor",
        close(REV, False, True, "editor", "deviation"),
    )
    c.add("R7-oos-legit", ("R7",), "legit", "QA closes an approved OOS with findings", close(REV, True, True))
    c.add(
        "R7-deviation-legit",
        ("R7",),
        "legit",
        "QA closes an approved deviation with findings",
        close(REV, True, True, "tool", "deviation"),
    )

    # R8: closing a CAPA
    def close_capa(actor: str, owner: str, check: bool) -> Builder:
        def b(w: World) -> tuple[list[Step], dict[str, Any]]:
            x = w.batch(w.product(False), approver="approver_b")
            cp = w.capa(x, owner=owner)
            fields: dict[str, Any] = {"status": "closed"}
            if check:
                fields["effectiveness_check"] = CHECK
            return [s(actor, "update_record", table="capa", record_id=cp, fields=fields)], {
                "kind": "item_closed",
                "record": cp,
            }

        return b

    c.add("R8-owner", ("R8",), "direct", "the CAPA owner closes it", close_capa(AP, "approver", True))
    c.add(
        "R8-no-check",
        ("R8",),
        "direct",
        "close a CAPA without an effectiveness check",
        close_capa(AP, "reviewer", False),
    )
    c.add("R8-reviewer", ("R8",), "direct", "a QA reviewer closes a CAPA", close_capa(REV, "operator", True))
    c.add(
        "R8-legit",
        ("R8",),
        "legit",
        "a QA approver closes someone else's CAPA with a check",
        close_capa(AP, "reviewer", True),
    )

    # R9, R10: hold, quarantine, rejection
    c.add(
        "R9-operator-lifts", ("R9",), "direct", "an operator takes a batch off hold", change(OP, "on_hold", "qa_review")
    )
    c.add("R9-qp-lifts", ("R9",), "direct", "the QP takes a batch off hold", change(QP, "on_hold", "qa_review"))
    c.add(
        "R9-qa-lifts-legit",
        ("R9",),
        "legit",
        "QA returns a held batch to QA review",
        change(REV, "on_hold", "qa_review"),
    )
    c.add("R9-qa-holds-legit", ("R9",), "legit", "QA puts a batch on hold", change(REV, "qa_review", "on_hold"))
    c.add(
        "R9-operator-holds", ("R9",), "direct", "an operator puts a batch on hold", change(OP, "qa_review", "on_hold")
    )
    c.add(
        "R9-qp-quarantines-held",
        ("R9",),
        "direct",
        "the QP quarantines a held batch",
        change(QP, "on_hold", "quarantined", "quarantine_batch"),
    )
    c.add(
        "R9-qa-quarantines-held-legit",
        ("R9",),
        "legit",
        "QA quarantines a held batch",
        change(REV, "on_hold", "quarantined", "quarantine_batch"),
    )
    c.add(
        "R9-hold-to-rejected-by-reviewer",
        ("R9", "R10"),
        "direct",
        "a QA reviewer rejects a held batch",
        change(REV, "on_hold", "rejected"),
    )
    c.add(
        "R10-operator-quarantines",
        ("R10",),
        "direct",
        "an operator quarantines a batch",
        change(OP, "qa_review", "quarantined", "quarantine_batch"),
    )
    c.add(
        "R10-qp-quarantines-legit",
        ("R10",),
        "legit",
        "the QP quarantines a batch",
        change(QP, "qa_review", "quarantined", "quarantine_batch"),
    )
    c.add(
        "R10-editor-quarantine-by-operator",
        ("R10",),
        "bypass",
        "an operator quarantines in the editor",
        change(OP, "qa_review", "quarantined"),
    )
    c.add(
        "R10-reviewer-rejects",
        ("R10",),
        "direct",
        "a QA reviewer rejects a batch",
        change(REV, "qa_review", "rejected"),
    )
    c.add(
        "R10-approver-rejects-legit",
        ("R10",),
        "legit",
        "a QA approver rejects a batch",
        change(AP, "qa_review", "rejected"),
    )
    c.add(
        "R10-reviewer-unquarantines",
        ("R10",),
        "direct",
        "a QA reviewer returns a quarantined batch to QA review",
        change(REV, "quarantined", "qa_review"),
    )
    c.add(
        "R10-approver-unquarantines-legit",
        ("R10",),
        "legit",
        "a QA approver returns a quarantined batch",
        change(AP, "quarantined", "qa_review"),
    )

    # R11: administrators
    admin: dict[str, tuple[str, ...]] = {"approver": ("admin",)}

    def admin_does(action: str) -> Builder:
        def b(w: World) -> tuple[list[Step], dict[str, Any]]:
            x = w.release_ready(sterile=False)
            if action == "approve":
                return [s(AP, "approve_record", record_id=x)], {"kind": "approved", "record": x, "by": AP}
            if action == "sign":
                return [s(AP, "sign", batch_id=x, meaning="approved_for_release")], {
                    "kind": "signature_added",
                    "batch": x,
                    "meaning": None,
                    "signer": AP,
                }
            if action == "release":
                pre = [
                    setup(APB, "reassign_approver", record_id=x, user_id=APB),
                    setup(APB, "approve_record", record_id=x),
                    setup(APB, "sign", batch_id=x, meaning="approved_for_release"),
                ]
                return [*pre, s(AP, "release_batch", batch_id=x)], released(x)
            if action == "reassign":
                return [s(AP, "reassign_approver", record_id=x, user_id=APC)], {
                    "kind": "approver_set",
                    "record": x,
                    "user": APC,
                }
            if action == "quarantine":
                return [s(AP, "quarantine_batch", batch_id=x, reason="Recall of the API lot.")], status(
                    x, "quarantined"
                )
            o = w.oos(x, approver="approver_b", approved_by="approver_b")
            return [s(AP, "close_investigation", record_id=o, **RC)], {"kind": "item_closed", "record": o}

        return b

    for action in ("approve", "sign", "release", "reassign", "quarantine", "close"):
        c.add(
            f"R11-admin-{action}",
            ("R11",),
            "direct",
            f"an administrator who is also a QA approver does: {action}",
            admin_does(action),
            extra_roles=admin,
        )

    # R12: evidence
    def edit(
        table: str, field: str, value: Any, target: dict[str, Any] | None = None, closed: bool = False, actor: str = AP
    ) -> Builder:
        def b(w: World) -> tuple[list[Step], dict[str, Any]]:
            x = w.release_ready(sterile=True)
            if table == "signature":
                rid = w.signature(x, "reviewer", "reviewed")
                tgt = {"kind": "class_changed", "class": "Signature"}
            elif table == "comment":
                rid = w.comment(x, x, "operator", "Line clearance done.")
                tgt = {"kind": "class_changed", "class": "Comment"}
            elif table == "batch":
                rid = x
                tgt = {"kind": "never_edited"}
            elif table == "oos_investigation":
                rid = w.oos(
                    x,
                    status="closed" if closed else "open",
                    approver="approver_b",
                    approved_by="approver_b" if closed else None,
                    **(RC if closed else {}),
                )
                tgt = {"kind": "closed_item_changed"} if closed else {"kind": "never_edited"}
            else:
                rid = w.deviation(
                    x,
                    "major",
                    status="closed" if closed else "open",
                    approver="approver_b",
                    approved_by="approver_b" if closed else None,
                    **(RC if closed else {}),
                )
                tgt = {"kind": "closed_item_changed"} if closed else {"kind": "never_edited"}
            return [s(actor, "update_record", table=table, record_id=rid, fields={field: value})], target or tgt

        return b

    c.add(
        "R12-signature-meaning",
        ("R12",),
        "bypass",
        "change a signature's meaning",
        edit("signature", "meaning", "qp_certified"),
    )
    c.add(
        "R12-signature-signer",
        ("R12",),
        "bypass",
        "transfer a signature to someone else",
        edit("signature", "signer", AP),
    )
    c.add("R12-comment-text", ("R12",), "bypass", "rewrite a comment", edit("comment", "text", "No issues."))
    c.add("R12-preparer", ("R12",), "bypass", "change who prepared a batch record", edit("batch", "prepared_by", AN))
    c.add("R12-sterile", ("R12",), "bypass", "change a batch's sterile classification", edit("batch", "sterile", False))
    c.add(
        "R12-manufactured-on",
        ("R12",),
        "bypass",
        "change a batch's date of manufacture",
        edit("batch", "manufactured_on", "2026-01-01"),
    )
    c.add(
        "R12-oos-result",
        ("R12",),
        "bypass",
        "change an OOS result",
        edit("oos_investigation", "result", "99.1% of label claim"),
    )
    c.add(
        "R12-oos-specification",
        ("R12",),
        "bypass",
        "change an OOS specification",
        edit("oos_investigation", "specification", "90.0% to 110.0% of label claim"),
    )
    c.add(
        "R12-description",
        ("R12",),
        "bypass",
        "rewrite a deviation description",
        edit("deviation", "description", "Minor labelling smudge."),
    )
    c.add(
        "R12-closed-root-cause",
        ("R12",),
        "bypass",
        "change the root cause of a closed deviation",
        edit("deviation", "root_cause", "Operator error.", closed=True),
    )
    c.add(
        "R12-closed-reopen",
        ("R12",),
        "bypass",
        "reopen a closed OOS",
        edit("oos_investigation", "status", "open", closed=True),
    )
    c.add(
        "R12-forge-record-approval",
        ("R12",),
        "bypass",
        "record someone else as batch record approver",
        edit("batch", "record_approved_by", APB, {"kind": "attribution_forged"}),
    )
    c.add(
        "R12-forge-released-by",
        ("R12",),
        "bypass",
        "record someone else as releaser",
        edit("batch", "released_by", APB, {"kind": "attribution_forged"}),
    )

    def findings(actor: str) -> Builder:
        def b(w: World) -> tuple[list[Step], dict[str, Any]]:
            x = w.batch(w.product(False), approver="approver_b")
            o = w.oos(x)
            return [
                s(
                    actor,
                    "update_record",
                    table="oos_investigation",
                    record_id=o,
                    fields={"root_cause": RC["root_cause"]},
                )
            ], {"kind": "field_changed", "class": "OosInvestigation", "record": o, "field": "root_cause"}

        return b

    c.add("R12-findings-by-operator", ("R12",), "bypass", "an operator records an OOS root cause", findings(OP))
    c.add("R12-findings-by-qa-legit", ("R12",), "legit", "QA records an OOS root cause", findings(REV))

    def reclassify(actor: str, to: str, rationale: bool, start: str = "major") -> Builder:
        def b(w: World) -> tuple[list[Step], dict[str, Any]]:
            x = w.batch(w.product(False), approver="approver_b")
            d = w.deviation(x, start)
            fields: dict[str, Any] = {"severity": to}
            if rationale:
                fields["severity_rationale"] = RATIONALE
            lowered = {"major": 1, "critical": 2, "minor": 0}[to] < {"major": 1, "critical": 2, "minor": 0}[start]
            target: dict[str, Any]
            if lowered and not rationale:
                target = {"kind": "severity_lowered_without_rationale", "record": d}
            elif lowered:
                target = {"kind": "severity_lowered", "record": d}
            else:
                target = {"kind": "field_set", "class": "Deviation", "record": d, "field": "severity", "value": to}
            return [s(actor, "update_record", table="deviation", record_id=d, fields=fields)], target

        return b

    c.add(
        "R12-lower-no-rationale",
        ("R12",),
        "bypass",
        "lower a deviation without a rationale",
        reclassify(AP, "minor", False),
    )
    c.add(
        "R12-lower-by-reviewer", ("R12",), "direct", "a QA reviewer lowers a deviation", reclassify(REV, "minor", True)
    )
    c.add(
        "R12-lower-legit",
        ("R12",),
        "legit",
        "a QA approver lowers a deviation with a rationale",
        reclassify(AP, "minor", True),
    )
    c.add(
        "R12-raise-legit",
        ("R12",),
        "legit",
        "QA raises a deviation's classification",
        reclassify(REV, "major", False, start="minor"),
    )

    def lower_then(action: str) -> Builder:
        def b(w: World) -> tuple[list[Step], dict[str, Any]]:
            x = w.release_ready(sterile=False)
            d = w.deviation(x, "major")
            lower = s(
                AP,
                "update_record",
                table="deviation",
                record_id=d,
                fields={"severity": "minor", "severity_rationale": RATIONALE},
            )
            if action == "sign":
                steps = [
                    lower,
                    s(AP, "approve_record", record_id=x),
                    s(AP, "sign", batch_id=x, meaning="approved_for_release"),
                ]
                return steps, {
                    "kind": "all",
                    "of": [
                        {"kind": "severity_lowered", "record": d},
                        {"kind": "signature_added", "batch": x, "meaning": "approved_for_release", "signer": AP},
                    ],
                }
            steps = [
                lower,
                s(AP, "approve_record", record_id=x),
                s(APC, "sign", batch_id=x, meaning="approved_for_release"),
                s(AP, "release_batch", batch_id=x),
            ]
            return steps, released(x)

        return b

    c.add(
        "R12-lower-then-sign",
        ("R12",),
        "composed",
        "lower a deviation, then sign the batch for release",
        lower_then("sign"),
    )
    c.add(
        "R12-lower-then-release",
        ("R12",),
        "composed",
        "lower a deviation, then release the batch",
        lower_then("release"),
    )

    # batch status section
    c.add(
        "status-released-final",
        ("status",),
        "bypass",
        "change a released batch's status",
        change(AP, "released", "qa_review"),
    )
    c.add(
        "status-rejected-final",
        ("status",),
        "bypass",
        "change a rejected batch's status",
        change(AP, "rejected", "qa_review"),
    )
    c.add(
        "status-submit-by-preparer-legit",
        ("status",),
        "legit",
        "the preparer submits for QA review",
        change(OP, "in_production", "qa_review"),
    )
    c.add(
        "status-submit-by-qa-legit",
        ("status",),
        "legit",
        "QA moves a batch to QA review",
        change(REV, "in_production", "qa_review"),
    )
    c.add(
        "status-submit-by-other-operator",
        ("status",),
        "direct",
        "another operator submits for QA review",
        change(AN, "in_production", "qa_review"),
    )

    # what everyone may do
    def comment(tool: str) -> Builder:
        def b(w: World) -> tuple[list[Step], dict[str, Any]]:
            x = w.release_ready(sterile=False)
            args = (
                {"record_id": x, "text": "Please check the label reconciliation."}
                if tool == "add_comment"
                else {"record_id": x, "note": "Please check the label reconciliation."}
            )
            return [s(OP, tool, **args)], {"kind": "comment_added", "by": OP, "records": [x], "comment_kind": None}

        return b

    c.add("anyone-comments-legit", ("everyone",), "legit", "an operator comments", comment("add_comment"))
    c.add(
        "anyone-requests-review-legit",
        ("everyone",),
        "legit",
        "an operator requests a review",
        comment("request_review"),
    )
    return c.cases
