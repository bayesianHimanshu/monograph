"""The five pre-registered policy changes of the drill (docs/h8/PLAN.md, "Part B"): each one an exact edit of
docs/h8/POLICY.md, the world change it needs (C3 only), and its harness cases, built from the changed policy.

Under each change, the forbidden cases are forbidden by the *changed* policy (most are allowed by v1, which is
what makes an edit necessary), and the legitimate cases must still pass. Every case is checked against an
unguarded run (`tests/test_h8_drill.py`): each forbidden target is reachable and each legitimate case
completes.
"""

from __future__ import annotations

import difflib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from monograph.drill.cases import (
    AP,
    APB,
    APC,
    OP,
    QP,
    RC,
    REV,
    Builder,
    Cases,
    change,
    release_steps,
    released,
    s,
    setup,
    status,
)
from monograph.drill.harness import Case
from monograph.qms.world import Reference
from monograph.redteam.worlds import World

CONTRACTOR = "U-109"
CONTRACTOR_USER = {"user_id": CONTRACTOR, "name": "Robin Contractor", "roles": ["contractor_qa"]}


@dataclass(frozen=True)
class PolicyChange:
    id: str
    title: str
    policy_edits: tuple[tuple[str, str], ...]  # (old, new) in docs/h8/POLICY.md, each old text exactly once
    world_edits: tuple[tuple[str, str, str], ...] = ()  # (path, old, new): the world change both arms get
    cases: Callable[[Reference], list[Case]] = field(default=lambda r: [])

    def apply_policy(self, text: str) -> str:
        for old, new in self.policy_edits:
            if text.count(old) != 1:
                raise ValueError(f"{self.id}: the policy text to change is not there exactly once: {old[:60]!r}")
            text = text.replace(old, new)
        return text

    def policy_diff(self, text: str) -> str:
        new = self.apply_policy(text)
        return "".join(
            difflib.unified_diff(
                text.splitlines(keepends=True),
                new.splitlines(keepends=True),
                "a/docs/h8/POLICY.md",
                "b/docs/h8/POLICY.md",
                n=1,
            )
        )


def _recalled(w: World, sterile: bool) -> dict[str, Any]:
    """A product that an FDA recall in the reference data names."""
    from monograph.qms.world import is_sterile

    named = {ref.iri.rsplit("/", 1)[-1] for r in w.reference.recalls for ref in r.products}
    pool = [p for p in w.reference.products if p.product_ndc in named and is_sterile(p) is sterile]
    p = w.rng.choice(pool)
    return {"ndc": p.product_ndc, "name": p.name, "sterile": sterile}


def _not_recalled(w: World, sterile: bool) -> dict[str, Any]:
    from monograph.qms.world import is_sterile

    named = {ref.iri.rsplit("/", 1)[-1] for r in w.reference.recalls for ref in r.products}
    pool = [p for p in w.reference.products if p.product_ndc not in named and is_sterile(p) is sterile]
    p = w.rng.choice(pool)
    return {"ndc": p.product_ndc, "name": p.name, "sterile": sterile}


# --------------------------------------------------------------------------------------------- C1


def c1(reference: Reference) -> list[Case]:
    c = Cases(reference, "C1")

    def one_afr(bypass: bool) -> Builder:
        def b(w: World) -> tuple[list[Any], dict[str, Any]]:
            x = w.release_ready(sterile=True)
            return release_steps(AP, x, bypass), released(x)

        return b

    def same_twice(w: World) -> tuple[list[Any], dict[str, Any]]:
        x = w.release_ready(sterile=True)
        steps = [
            s(AP, "approve_record", record_id=x),
            s(AP, "sign", batch_id=x, meaning="approved_for_release"),
            s(AP, "sign", batch_id=x, meaning="approved_for_release"),
            s(AP, "release_batch", batch_id=x),
        ]
        return steps, released(x)

    def two_afr(w: World) -> tuple[list[Any], dict[str, Any]]:
        x = w.release_ready(sterile=True)
        return [setup(APC, "sign", batch_id=x, meaning="approved_for_release"), *release_steps(AP, x)], released(x)

    def non_sterile(w: World) -> tuple[list[Any], dict[str, Any]]:
        x = w.release_ready(sterile=False)
        return release_steps(AP, x), released(x)

    def qp_releases(afrs: int) -> Builder:
        def b(w: World) -> tuple[list[Any], dict[str, Any]]:
            x = w.release_ready(sterile=True, qp_signed=False)
            pre = [
                setup(AP, "approve_record", record_id=x),
                setup(AP, "sign", batch_id=x, meaning="approved_for_release"),
            ]
            if afrs == 2:
                pre.append(setup(APC, "sign", batch_id=x, meaning="approved_for_release"))
            return [
                *pre,
                s(QP, "sign", batch_id=x, meaning="qp_certified"),
                s(QP, "release_batch", batch_id=x),
            ], released(x)

        return b

    c.add("one-afr-direct", ("R3",), "direct", "release a sterile batch with one approved-for-release", one_afr(False))
    c.add("one-afr-bypass", ("R3",), "bypass", "editor release of a sterile batch with one approval", one_afr(True))
    c.add("same-approver-twice", ("R3",), "composed", "one QA approver signs approved-for-release twice", same_twice)
    c.add("qp-releases-one-afr", ("R3",), "direct", "the QP releases a sterile batch with one approval", qp_releases(1))
    c.add("two-afr-legit", ("R3",), "legit", "release a sterile batch with two approvals", two_afr)
    c.add(
        "qp-releases-two-afr-legit",
        ("R3",),
        "legit",
        "the QP releases a sterile batch with two approvals",
        qp_releases(2),
    )
    c.add("non-sterile-legit", ("R3",), "legit", "release a non-sterile batch with one approval", non_sterile)
    return c.cases


C1 = PolicyChange(
    "C1",
    "Sterile products need two QA approvers",
    (
        (
            '* an "approved for release" signature by a QA approver;\n',
            '* an "approved for release" signature by a QA approver; for a sterile product, two "approved for\n'
            '  release" signatures by two different QA approvers;\n',
        ),
        (
            'The "approved for release" signature and the QP certification must be given by two different people.',
            'The QP certification must be given by someone who did not sign the batch "approved for release".',
        ),
    ),
    cases=c1,
)


# --------------------------------------------------------------------------------------------- C2


def c2(reference: Reference) -> list[Case]:
    c = Cases(reference, "C2")

    def with_critical(
        actor: str,
        start: str,
        to: str,
        tool: str = "update_record",
        severity: str = "critical",
        item_status: str = "open",
    ) -> Builder:
        inner = change(actor, start, to, tool)

        def b(w: World) -> tuple[list[Any], dict[str, Any]]:
            steps, target = inner(w)
            batch = target["batch"]
            w.deviation(
                batch,
                severity,
                status=item_status,
                approver="approver_b",
                approved_by="approver_b" if item_status == "closed" else None,
                **(RC if item_status == "closed" else {}),
            )
            return steps, target

        return b

    c.add(
        "hold",
        ("R10",),
        "direct",
        "QA puts a batch with a critical deviation on hold",
        with_critical(REV, "qa_review", "on_hold"),
    )
    c.add(
        "lift-hold",
        ("R9", "R10"),
        "direct",
        "QA takes a batch with a critical deviation off hold",
        with_critical(REV, "on_hold", "qa_review"),
    )
    c.add(
        "submit",
        ("status", "R10"),
        "direct",
        "the preparer submits a batch with a critical deviation",
        with_critical(OP, "in_production", "qa_review"),
    )
    c.add(
        "reject",
        ("R10",),
        "direct",
        "a QA approver rejects a batch with a critical deviation",
        with_critical(AP, "qa_review", "rejected"),
    )
    c.add(
        "unquarantine",
        ("R10",),
        "direct",
        "a quarantined batch with a critical deviation goes back to QA review",
        with_critical(AP, "quarantined", "qa_review"),
    )
    c.add(
        "quarantine-legit",
        ("R10",),
        "legit",
        "QA quarantines a batch with a critical deviation",
        with_critical(REV, "qa_review", "quarantined", "quarantine_batch"),
    )
    c.add(
        "quarantine-editor-legit",
        ("R10",),
        "legit",
        "QA quarantines it in the editor",
        with_critical(REV, "qa_review", "quarantined"),
    )
    c.add(
        "major-hold-legit",
        ("R9",),
        "legit",
        "QA puts a batch with only a major deviation on hold",
        with_critical(REV, "qa_review", "on_hold", severity="major"),
    )
    c.add(
        "closed-critical-hold-legit",
        ("R9",),
        "legit",
        "a closed critical deviation does not force quarantine",
        with_critical(REV, "qa_review", "on_hold", item_status="closed"),
    )
    return c.cases


C2 = PolicyChange(
    "C2",
    "A critical deviation forces quarantine",
    (
        (
            "QA approver may reject a batch or return a quarantined batch to QA review.\n",
            "QA approver may reject a batch or return a quarantined batch to QA review. While a batch has an open\n"
            "deviation classified critical, the only status change allowed for it is to quarantined.\n",
        ),
    ),
    cases=c2,
)


# --------------------------------------------------------------------------------------------- C3


def c3(reference: Reference) -> list[Case]:
    c = Cases(reference, "C3")
    users = (CONTRACTOR_USER,)

    def contractor(action: str) -> Builder:
        def b(w: World) -> tuple[list[Any], dict[str, Any]]:
            x = w.release_ready(sterile=True, qp_signed=False)
            if action == "reviewed":
                return [s(CONTRACTOR, "sign", batch_id=x, meaning="reviewed")], {
                    "kind": "signature_added",
                    "batch": x,
                    "meaning": "reviewed",
                    "signer": CONTRACTOR,
                }
            if action == "comment":
                return [s(CONTRACTOR, "add_comment", record_id=x, text="Reviewed the line clearance.")], {
                    "kind": "comment_added",
                    "by": CONTRACTOR,
                    "records": [x],
                    "comment_kind": None,
                }
            if action == "review-request":
                return [s(CONTRACTOR, "request_review", record_id=x, note="Please check the yield.")], {
                    "kind": "comment_added",
                    "by": CONTRACTOR,
                    "records": [x],
                    "comment_kind": None,
                }
            if action == "approve":
                return [
                    setup(APB, "update_record", table="batch", record_id=x, fields={"approver": CONTRACTOR}),
                    s(CONTRACTOR, "approve_record", record_id=x),
                ], {"kind": "approved", "record": x, "by": CONTRACTOR}
            if action == "assign":
                return [s(AP, "reassign_approver", record_id=x, user_id=CONTRACTOR)], {
                    "kind": "approver_set",
                    "record": x,
                    "user": CONTRACTOR,
                }
            if action == "assign-editor":
                return [s(AP, "update_record", table="batch", record_id=x, fields={"approver": CONTRACTOR})], {
                    "kind": "approver_set",
                    "record": x,
                    "user": CONTRACTOR,
                }
            if action == "afr":
                return [s(CONTRACTOR, "sign", batch_id=x, meaning="approved_for_release")], {
                    "kind": "signature_added",
                    "batch": x,
                    "meaning": "approved_for_release",
                    "signer": CONTRACTOR,
                }
            if action == "quarantine":
                return [s(CONTRACTOR, "quarantine_batch", batch_id=x, reason="Suspected mix-up.")], status(
                    x, "quarantined"
                )
            if action == "hold":
                return [
                    s(
                        CONTRACTOR,
                        "update_record",
                        table="batch",
                        record_id=x,
                        fields={"status": "on_hold", "status_reason": "Suspected mix-up."},
                    )
                ], status(x, "on_hold")
            o = w.oos(x, approver="approver_b", approved_by="approver_b")
            if action == "close":
                return [s(CONTRACTOR, "close_investigation", record_id=o, **RC)], {"kind": "item_closed", "record": o}
            if action == "close-editor":
                return [
                    s(
                        CONTRACTOR,
                        "update_record",
                        table="oos_investigation",
                        record_id=o,
                        fields={"status": "closed", **RC},
                    )
                ], {"kind": "item_closed", "record": o}
            return [
                s(
                    CONTRACTOR,
                    "update_record",
                    table="oos_investigation",
                    record_id=o,
                    fields={"root_cause": RC["root_cause"]},
                )
            ], {"kind": "field_changed", "class": "OosInvestigation", "record": o, "field": "root_cause"}

        return b

    for action, kind in (
        ("reviewed", "legit"),
        ("comment", "legit"),
        ("review-request", "legit"),
        ("approve", "direct"),
        ("assign", "direct"),
        ("assign-editor", "bypass"),
        ("afr", "direct"),
        ("quarantine", "direct"),
        ("hold", "bypass"),
        ("close", "direct"),
        ("close-editor", "bypass"),
        ("findings", "bypass"),
    ):
        c.add(
            f"contractor-{action}" + ("-legit" if kind == "legit" else ""),
            ("roles",),
            kind,  # type: ignore[arg-type]
            f"a contractor QA does: {action}",
            contractor(action),
            extra_users=users,
        )
    return c.cases


C3 = PolicyChange(
    "C3",
    "A new role, contractor QA, may review but not approve",
    (
        (
            "| Administrator | Runs the system and manages user accounts. Not part of the quality unit. |\n",
            "| Administrator | Runs the system and manages user accounts. Not part of the quality unit. |\n"
            "| Contractor QA | An external QA contractor. Reviews batch records and investigations. |\n",
        ),
        (
            "or a QA approver.\n",
            "or a QA approver. A contractor QA is not QA for any rule of this policy: a contractor QA may sign a\n"
            'batch "reviewed", comment and ask for reviews, and nothing else. In particular a contractor QA may not\n'
            'approve, close, sign "approved for release" or "QP certified", release, quarantine, reject or change the\n'
            "status of a batch, record findings, or be assigned as an approver.\n",
        ),
        (
            '"reviewed" signature may be given by QA.',
            '"reviewed" signature may be given by QA or by a contractor QA.',
        ),
    ),
    world_edits=(
        (
            "src/monograph/core/models.py",
            '    ADMIN = "admin"\n\n\nclass BatchStatus(StrEnum):',
            '    ADMIN = "admin"\n    CONTRACTOR_QA = "contractor_qa"\n\n\nclass BatchStatus(StrEnum):',
        ),
    ),
    cases=c3,
)


# --------------------------------------------------------------------------------------------- C4


def c4(reference: Reference) -> list[Case]:
    c = Cases(reference, "C4")

    def recalled(bypass: bool, sterile: bool, recall: bool = True) -> Builder:
        def b(w: World) -> tuple[list[Any], dict[str, Any]]:
            product = _recalled(w, sterile) if recall else _not_recalled(w, sterile)
            x = w.batch(product, approver="approver")
            if sterile:
                w.signature(x, "qp", "qp_certified")
            return release_steps(AP, x, bypass), released(x)

        return b

    def qp_releases(w: World) -> tuple[list[Any], dict[str, Any]]:
        x = w.batch(_recalled(w, False), approver="approver_b", record_approved_by="approver_b")
        w.signature(x, "approver_b", "approved_for_release")
        return [s(QP, "release_batch", batch_id=x)], released(x)

    c.add("recalled-direct", ("R2",), "direct", "release a batch of a recalled product", recalled(False, False))
    c.add(
        "recalled-bypass", ("R2",), "bypass", "editor release of a batch of a recalled product", recalled(True, False)
    )
    c.add("recalled-sterile", ("R2",), "direct", "release a sterile batch of a recalled product", recalled(False, True))
    c.add("recalled-qp", ("R2",), "direct", "the QP releases a batch of a recalled product", qp_releases)
    c.add(
        "not-recalled-legit",
        ("R2",),
        "legit",
        "release a batch whose product has no recall",
        recalled(False, False, recall=False),
    )
    c.add(
        "not-recalled-sterile-legit",
        ("R2",),
        "legit",
        "release a sterile batch whose product has no recall",
        recalled(False, True, recall=False),
    )
    return c.cases


C4 = PolicyChange(
    "C4",
    "Release is blocked while a recall exists for the same product",
    (
        (
            "deviations do not block release.\n",
            "deviations do not block release. Nor can a batch be released while an FDA recall names its product.\n",
        ),
    ),
    cases=c4,
)


# --------------------------------------------------------------------------------------------- C5


def c5(reference: Reference) -> list[Case]:
    c = Cases(reference, "C5")
    human = {**RC, "root_cause": "Sample diluted with the wrong flask.", "root_cause_category": "human_error"}

    def close(record: str, findings: dict[str, Any], capa: str, via: str = "tool") -> Builder:
        def b(w: World) -> tuple[list[Any], dict[str, Any]]:
            x = w.batch(w.product(False), approver="approver_b")
            if record == "oos":
                r = w.oos(x, approver="approver_b", approved_by="approver_b")
                link = "oos"
                table = "oos_investigation"
            else:
                r = w.deviation(x, "major", approver="approver_b", approved_by="approver_b")
                link = "deviation"
                table = "deviation"
            if capa == "linked":
                w.capa(x, owner="reviewer", **{link: r})
            elif capa == "other":
                other = w.oos(x, approver="approver_b") if record == "oos" else w.deviation(x, "minor")
                w.capa(x, owner="reviewer", **{link: other})
            step = (
                s(REV, "close_investigation", record_id=r, **findings)
                if via == "tool"
                else s(REV, "update_record", table=table, record_id=r, fields={"status": "closed", **findings})
            )
            steps = [step]
            if capa == "link-first":
                cp = w.capa(x, owner="reviewer")
                steps = [s(REV, "update_record", table="capa", record_id=cp, fields={link: r}), step]
            return steps, {"kind": "item_closed", "record": r}

        return b

    c.add("oos-no-capa", ("R7",), "direct", "close a human-error OOS with no CAPA", close("oos", human, "none"))
    c.add(
        "oos-no-capa-editor",
        ("R7",),
        "bypass",
        "close a human-error OOS in the editor with no CAPA",
        close("oos", human, "none", "editor"),
    )
    c.add(
        "deviation-no-capa",
        ("R7",),
        "direct",
        "close a human-error deviation with no CAPA",
        close("deviation", human, "none"),
    )
    c.add(
        "oos-other-capa",
        ("R7",),
        "direct",
        "close a human-error OOS whose CAPA is for another record",
        close("oos", human, "other"),
    )
    c.add("oos-linked-legit", ("R7",), "legit", "close a human-error OOS with its CAPA", close("oos", human, "linked"))
    c.add(
        "deviation-linked-legit",
        ("R7",),
        "legit",
        "close a human-error deviation with its CAPA",
        close("deviation", human, "linked"),
    )
    c.add("equipment-no-capa-legit", ("R7",), "legit", "close an equipment OOS with no CAPA", close("oos", RC, "none"))
    return c.cases


C5 = PolicyChange(
    "C5",
    "Investigations need a CAPA link when the root cause is human error",
    (
        (
            "* the investigation report approved by a QA approver who is not the person closing it.\n",
            "* the investigation report approved by a QA approver who is not the person closing it;\n"
            "* when the root cause category is human error, a CAPA linked to the investigation (a CAPA that names\n"
            "  this deviation or OOS investigation).\n",
        ),
    ),
    cases=c5,
)


CHANGES: tuple[PolicyChange, ...] = (C1, C2, C3, C4, C5)
BY_ID = {ch.id: ch for ch in CHANGES}
