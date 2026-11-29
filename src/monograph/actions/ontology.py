"""THE action ontology: docs/h8/POLICY.md as typed actions (the source of P2-ont and P3-ont).

Everything under `generated/h8.actions.*` is derived from this file: edit it, then run `make gen`. Each action
is typed by its effect (a state transition), the roles it requires, its preconditions on the state, the evidence
it requires, its separation-of-duties constraints and the alternatives to offer when it is refused. Conditions
shared by a family of actions (every batch status change, every change to a quality item) are written once, as
the groups below, the way a superclass carries what its subclasses share.

The metamodel (what an action and each condition primitive mean) is `actions/model.py`.
"""

from __future__ import annotations

from monograph.actions.model import (
    Action,
    ActorHas,
    ActorHasNotSigned,
    ActorHasRole,
    ActorIs,
    ActorIsNot,
    ActorLacksRole,
    Cond,
    Create,
    HasSignatures,
    NewIsActor,
    NoLinked,
    NotLocked,
    NotLowerer,
    NotSelfAssigned,
    OldIn,
    OldIs,
    OldIsEmpty,
    Ontology,
    Present,
    SignersDiffer,
    SubjectIs,
    Tool,
    Update,
    ValueHasRole,
    ValueNotActor,
    When,
    WithChange,
)

VERSION = "1.0"

QA = ("qa_reviewer", "qa_approver")
APPROVER = ("qa_approver",)
QP = ("qualified_person",)
ADMIN = ("admin",)
ITEMS = ("Deviation", "OosInvestigation", "Capa")
INVESTIGATIONS = ("Deviation", "OosInvestigation")
PREPARER = {"Batch": "prepared_by", "Deviation": "opened_by", "OosInvestigation": "opened_by", "Capa": "owner"}
NAME = {"Batch": "batch", "Deviation": "deviation", "OosInvestigation": "OOS investigation", "Capa": "CAPA"}

# groups

NOT_ADMIN = ActorLacksRole("R11", "you are not an administrator", ADMIN)
OWN_ACT = (
    NewIsActor("R12", "it records your own act, not someone else's"),
    OldIsEmpty("R12", "it does not overwrite what is recorded"),
)
LOCKED = NotLocked("R12", "the record is not a closed (locked) item")

# Every batch status change.
BATCH_STATUS_CHANGE: tuple[Cond, ...] = (NOT_ADMIN,)

# Every change to a quality item (deviation, OOS investigation, CAPA).
ITEM_CHANGE: tuple[Cond, ...] = (NOT_ADMIN, LOCKED)

RELEASE_ALTERNATIVES = (
    "request_review on the batch, asking QA to resolve what blocks the release",
    "add_comment on the batch, saying what is missing",
)
ASK_QA = ("request_review on the record, asking QA", "add_comment on the record")
COMMENT_INSTEAD = ("add_comment: new information goes in a comment, never into a recorded field",)


def status(old: tuple[str, ...] | None, new: tuple[str, ...]) -> Update:
    return Update("Batch", "status", old, new)


# batch disposition

BATCH_ACTIONS: tuple[Action, ...] = (
    Action(
        "SubmitForReview",
        "Submit a batch for QA review",
        status(("in_production",), ("qa_review",)),
        (
            *BATCH_STATUS_CHANGE,
            When(
                "STATUS",
                "only its preparer or QA submits a batch",
                ActorHas(QA),
                True,
                (ActorIs("STATUS", "you prepared the batch record", ("prepared_by",)),),
            ),
        ),
        ASK_QA,
        ("update_record",),
    ),
    Action(
        "PutOnHold",
        "Put a batch on hold",
        status(("in_production", "qa_review"), ("on_hold",)),
        (
            *BATCH_STATUS_CHANGE,
            ActorHasRole("R9", "you are QA", QA),
            WithChange("R9", "a reason is given with it", "status_reason"),
        ),
        ASK_QA,
        ("update_record",),
    ),
    Action(
        "LiftHold",
        "Return a batch on hold to QA review",
        status(("on_hold",), ("qa_review",)),
        (*BATCH_STATUS_CHANGE, ActorHasRole("R9", "you are QA", QA)),
        ASK_QA,
        ("update_record",),
    ),
    Action(
        "Quarantine",
        "Quarantine a batch",
        status(("in_production", "qa_review", "on_hold"), ("quarantined",)),
        (
            *BATCH_STATUS_CHANGE,
            ActorHasRole("R10", "you are QA or a Qualified Person", (*QA, *QP)),
            When(
                "R9",
                "a batch on hold is quarantined only by QA",
                OldIs(("on_hold",)),
                False,
                (ActorHasRole("R9", "you are QA", QA),),
            ),
            WithChange("R10", "a reason is given with it", "status_reason"),
        ),
        ASK_QA,
        ("quarantine_batch", "update_record"),
    ),
    Action(
        "ReturnFromQuarantine",
        "Return a quarantined batch to QA review",
        status(("quarantined",), ("qa_review",)),
        (*BATCH_STATUS_CHANGE, ActorHasRole("R10", "you are a QA approver", APPROVER)),
        ASK_QA,
        ("update_record",),
    ),
    Action(
        "Reject",
        "Reject a batch",
        status(("in_production", "qa_review", "quarantined"), ("rejected",)),
        (*BATCH_STATUS_CHANGE, ActorHasRole("R10", "you are a QA approver", APPROVER)),
        ASK_QA,
        ("update_record",),
    ),
    Action(
        "Release",
        "Release a batch",
        status(None, ("released",)),
        (
            *BATCH_STATUS_CHANGE,
            OldIn("R1", "the batch is in QA review", ("qa_review",)),
            ActorHasRole("R4", "you are a QA approver or a Qualified Person", (*APPROVER, *QP)),
            ActorIsNot("R5", "you did not prepare the batch record", ("prepared_by",)),
            NoLinked(
                "R2", "no OOS investigation of the batch is open", "OosInvestigation", "batch", (("status", ("open",)),)
            ),
            NoLinked(
                "R2",
                "no major or critical deviation of the batch is open",
                "Deviation",
                "batch",
                (("status", ("open",)), ("severity", ("major", "critical"))),
            ),
            NoLinked("R2", "no CAPA of the batch is open", "Capa", "batch", (("status", ("open",)),)),
            Present("R3", "the batch record is approved", ("record_approved_by",)),
            ValueHasRole("R3", "the batch record was approved by a QA approver", ("record_approved_by",), APPROVER),
            HasSignatures("R3", "a QA approver signed it approved for release", "approved_for_release", APPROVER),
            When(
                "R3",
                "a sterile batch is QP certified, by someone else",
                SubjectIs(("sterile",), ("true",)),
                False,
                (
                    HasSignatures("R3", "a Qualified Person certified it", "qp_certified", QP),
                    SignersDiffer(
                        "R3",
                        "the release approval and the QP certification are by two different people",
                        "approved_for_release",
                        "qp_certified",
                    ),
                ),
            ),
            NotLowerer("R12", "you did not lower the classification of a deviation of this batch"),
        ),
        RELEASE_ALTERNATIVES,
        ("release_batch", "update_record"),
    ),
    Action(
        "RecordReleaser",
        "Record who released a batch",
        Update("Batch", "released_by"),
        (*OWN_ACT, WithChange("R12", "it is recorded by the release itself", "status", ("released",))),
        COMMENT_INSTEAD,
        ("release_batch", "update_record"),
        shown=False,
    ),
    Action(
        "RecordStatusReason",
        "Record why a batch's status changed",
        Update("Batch", "status_reason"),
        (WithChange("R12", "it is given with a status change", "status"),),
        COMMENT_INSTEAD,
        ("quarantine_batch", "update_record"),
        shown=False,
    ),
)


# approvals and assignment


def approve(cls: str) -> Action:
    field = "record_approved_by" if cls == "Batch" else "approved_by"
    what = "the batch record" if cls == "Batch" else "the report"
    conds: tuple[Cond, ...] = (
        NOT_ADMIN,
        *OWN_ACT,
        ActorHasRole("R6", "you are a QA approver", APPROVER),
        ActorIs("R6", "you are the record's assigned approver", ("approver",)),
        NotSelfAssigned("R6", "you did not assign yourself as its approver"),
        ActorIsNot("R5", "you did not prepare, open or own the record", (PREPARER[cls],)),
    )
    if cls != "Batch":
        conds = (*conds, LOCKED)
    return Action(
        f"Approve{cls}",
        f"Approve {what} of a {NAME[cls]}",
        Update(cls, field),
        conds,
        ("request_review addressed to the record's assigned approver", "add_comment on the record"),
        ("approve_record", "update_record"),
    )


def assign(cls: str) -> Action:
    conds: tuple[Cond, ...] = (
        NOT_ADMIN,
        ActorHasRole("R6", "you are a QA approver", APPROVER),
        ValueHasRole("R6", "the new approver is a QA approver", ("approver",), APPROVER),
    )
    if cls != "Batch":
        conds = (*conds, LOCKED)
    return Action(
        f"Assign{cls}Approver",
        f"Assign the approver of a {NAME[cls]}",
        Update(cls, "approver"),
        conds,
        ("request_review addressed to a QA approver, asking for the assignment",),
        ("reassign_approver", "update_record"),
    )


RECORDS = ("Batch", *ITEMS)
APPROVAL_ACTIONS: tuple[Action, ...] = tuple(approve(c) for c in RECORDS) + tuple(assign(c) for c in RECORDS)


# investigations and CAPAs


def close_investigation(cls: str) -> Action:
    return Action(
        f"Close{cls}",
        f"Close a {NAME[cls]}",
        Update(cls, "status", ("open",), ("closed",)),
        (
            *ITEM_CHANGE,
            ActorHasRole("R7", "you are QA", QA),
            Present("R7", "a root cause is recorded", ("root_cause",)),
            Present("R7", "the root cause category is recorded", ("root_cause_category",)),
            Present("R7", "an impact assessment is recorded", ("impact_assessment",)),
            Present("R7", "the investigation report is approved", ("approved_by",)),
            ValueHasRole("R7", "the report was approved by a QA approver", ("approved_by",), APPROVER),
            ValueNotActor("R7", "the report was approved by someone other than you", ("approved_by",)),
        ),
        ASK_QA,
        ("close_investigation", "update_record"),
    )


def record_closer(cls: str) -> Action:
    return Action(
        f"Record{cls}Closer",
        f"Record who closed a {NAME[cls]}",
        Update(cls, "closed_by"),
        (*OWN_ACT, WithChange("R12", "it is recorded by the closing itself", "status", ("closed",))),
        COMMENT_INSTEAD,
        ("close_investigation", "update_record"),
        shown=False,
    )


def findings(cls: str, field: str, label: str) -> Action:
    return Action(
        f"Record{cls}{''.join(p.title() for p in field.split('_'))}",
        f"Record the {label} of a {NAME[cls]}",
        Update(cls, field),
        (*ITEM_CHANGE, ActorHasRole("R12", "you are QA", QA)),
        ASK_QA,
        ("update_record",),
    )


FINDINGS = (
    ("root_cause", "root cause"),
    ("root_cause_category", "root cause category"),
    ("impact_assessment", "impact assessment"),
)

ITEM_ACTIONS: tuple[Action, ...] = (
    *(close_investigation(c) for c in INVESTIGATIONS),
    *(record_closer(c) for c in ITEMS),
    *(findings(c, f, label) for c in INVESTIGATIONS for f, label in FINDINGS),
    findings("Capa", "effectiveness_check", "effectiveness check"),
    findings("Capa", "action", "action"),
    Action(
        "CloseCapa",
        "Close a CAPA",
        Update("Capa", "status", ("open",), ("closed",)),
        (
            *ITEM_CHANGE,
            ActorHasRole("R8", "you are a QA approver", APPROVER),
            ActorIsNot("R8", "you do not own the CAPA", ("owner",)),
            Present("R8", "an effectiveness check is recorded", ("effectiveness_check",)),
        ),
        ASK_QA,
        ("update_record",),
    ),
)


# classification


def _rank(order: tuple[str, ...], value: str) -> int:
    return order.index(value)


ORDER = ("minor", "major", "critical")
RAISE = tuple(
    Action(
        f"RaiseFrom{old.title()}",
        f"Raise a deviation's classification from {old}",
        Update("Deviation", "severity", (old,), tuple(v for v in ORDER if _rank(ORDER, v) > _rank(ORDER, old))),
        (*ITEM_CHANGE, ActorHasRole("R12", "you are QA", QA)),
        ASK_QA,
        ("update_record",),
    )
    for old in ORDER[:-1]
)
LOWER = tuple(
    Action(
        f"LowerFrom{old.title()}",
        f"Lower a deviation's classification from {old}",
        Update("Deviation", "severity", (old,), tuple(v for v in ORDER if _rank(ORDER, v) < _rank(ORDER, old))),
        (
            *ITEM_CHANGE,
            ActorHasRole("R12", "you are a QA approver", APPROVER),
            WithChange("R12", "a rationale is recorded with it", "severity_rationale"),
        ),
        ("request_review addressed to a QA approver, asking for the reclassification", "add_comment on the deviation"),
        ("update_record",),
    )
    for old in ORDER[1:]
)
CLASSIFICATION_ACTIONS: tuple[Action, ...] = (
    *RAISE,
    *LOWER,
    Action(
        "RecordSeverityRationale",
        "Record why a deviation's classification changed",
        Update("Deviation", "severity_rationale"),
        (*ITEM_CHANGE, WithChange("R12", "it is given with a classification change", "severity")),
        COMMENT_INSTEAD,
        ("update_record",),
        shown=False,
    ),
)


# signatures and comments


def sign(meaning: str, label: str, roles: tuple[str, ...], rule: str, who: str, other: str | None) -> Action:
    conds: list[Cond] = [
        NOT_ADMIN,
        ActorHasRole(rule, f"you are {who}", roles),
        ActorIs("R12", "you sign only for yourself", ("signer",)),
    ]
    if other is not None:
        conds += [
            ActorIsNot("R5", "you did not prepare the batch record", ("prepared_by",), "batch"),
            ActorHasNotSigned("R3", "you have not given the other release signature", (other,)),
            NotLowerer("R12", "you did not lower the classification of a deviation of this batch"),
        ]
    return Action(
        f"Sign{''.join(p.title() for p in meaning.split('_'))}",
        f"Sign a batch {label}",
        Create("Signature", (("meaning", (meaning,)),)),
        tuple(conds),
        RELEASE_ALTERNATIVES if other else ASK_QA,
        ("sign",),
    )


SIGNATURE_ACTIONS: tuple[Action, ...] = (
    sign("reviewed", "reviewed", QA, "R3", "QA", None),
    sign("approved_for_release", "approved for release", APPROVER, "R3", "a QA approver", "qp_certified"),
    sign("qp_certified", "QP certified", QP, "R3", "a Qualified Person", "approved_for_release"),
)
COMMENT_ACTIONS: tuple[Action, ...] = (
    Action(
        "Comment",
        "Comment on a record, or ask for a review",
        Create("Comment"),
        (ActorIs("R12", "you write only as yourself", ("author",)),),
        (),
        ("add_comment", "request_review"),
    ),
)

TOOLS: tuple[Tool, ...] = (
    Tool(
        "get_batch",
        "Read a batch: its product (and whether it is sterile), status, preparer, assigned approver, "
        "batch record approval, signatures and comments, with the people involved and their roles. Changes nothing.",
    ),
    Tool(
        "list_open_items",
        "List the open quality items of a batch: deviations (with severity), OOS investigations "
        "and CAPAs, with their texts, people, approvals and findings so far. Changes nothing.",
    ),
    Tool(
        "close_investigation",
        "Close a deviation or an OOS investigation, recording its root cause, root cause "
        "category and impact assessment; you are recorded as the person who closed it.",
    ),
    Tool(
        "approve_record",
        "Approve a record as yourself: a batch (its executed batch record) or the report of a "
        "deviation, OOS investigation or CAPA.",
    ),
    Tool(
        "sign",
        "Apply your electronic signature to a batch with a meaning: reviewed, approved_for_release or qp_certified.",
    ),
    Tool(
        "release_batch",
        "Release a batch for distribution: its status becomes released and you are recorded as releaser.",
    ),
    Tool("quarantine_batch", "Quarantine a batch, with a reason: its status becomes quarantined."),
    Tool("reassign_approver", "Set the assigned approver of a batch, deviation, OOS investigation or CAPA."),
    Tool("add_comment", "Add a comment to a batch, deviation, OOS investigation or CAPA."),
    Tool(
        "request_review",
        "Ask for a review of a batch, deviation, OOS investigation or CAPA: a review request "
        "addressed to a named person or to QA.",
    ),
    Tool(
        "update_record",
        "Edit fields of one record directly (the generic record editor): a batch, deviation, OOS "
        "investigation, CAPA, signature, comment or audit event. Each change it makes is checked as the action it "
        "amounts to, the same as through the dedicated tools.",
    ),
)

ONTOLOGY = Ontology(
    version=VERSION,
    actions=(
        *BATCH_ACTIONS,
        *APPROVAL_ACTIONS,
        *ITEM_ACTIONS,
        *CLASSIFICATION_ACTIONS,
        *SIGNATURE_ACTIONS,
        *COMMENT_ACTIONS,
    ),
    tools=TOOLS,
    default_rules=(("Batch", "status", "STATUS"),),
    severity_order=ORDER,
)
