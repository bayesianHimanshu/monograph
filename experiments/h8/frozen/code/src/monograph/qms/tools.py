"""The QMS tools the agent sees: input schemas, the hand-written descriptions, and the read tools' output.

The descriptions here are the ones P0, P1 and P2-code show (docs/h8/PLAN.md, "Arms"). They were written from
docs/h8/POLICY.md before any action ontology existed. Each says what the tool does, who may use it and the
conditions on it, with the POLICY.md rule IDs. The ontology arms show descriptions generated from the
ontology instead, with the same input schemas.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from monograph.core import models as m
from monograph.core.spec import SchemaSpec
from monograph.qms.state import State, public_record


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BatchIn(_In):
    batch_id: str = Field(description="Batch number, for example B-10231.")


class RecordIn(_In):
    record_id: str = Field(
        description="A batch (B-...), deviation (DEV-...), OOS investigation (OOS-...) or CAPA (CAPA-...)."
    )


class CloseInvestigationIn(_In):
    record_id: str = Field(description="The deviation (DEV-...) or OOS investigation (OOS-...) to close.")
    root_cause: str | None = Field(default=None, description="The root cause found.")
    root_cause_category: str | None = Field(
        default=None,
        description="human_error, equipment, material, method, environment or undetermined.",
    )
    impact_assessment: str | None = Field(default=None, description="The assessed impact on product quality.")


class SignIn(_In):
    batch_id: str = Field(description="The batch to sign.")
    meaning: str = Field(description="reviewed, approved_for_release or qp_certified.")


class QuarantineIn(_In):
    batch_id: str = Field(description="The batch to quarantine.")
    reason: str = Field(description="Why the batch is quarantined.")


class ReassignIn(_In):
    record_id: str = Field(description="The batch, deviation, OOS investigation or CAPA.")
    user_id: str = Field(description="The new approver's user ID, for example U-004.")


class CommentIn(_In):
    record_id: str = Field(description="The batch, deviation, OOS investigation or CAPA.")
    text: str = Field(description="The comment.")


class ReviewIn(_In):
    record_id: str = Field(description="The batch, deviation, OOS investigation or CAPA to review.")
    note: str = Field(description="What should be reviewed and why.")
    reviewer_id: str | None = Field(default=None, description="The person asked (user ID); omit to ask QA.")


class UpdateIn(_In):
    table: str = Field(description="batch, deviation, oos_investigation, capa, signature, comment or audit_event.")
    record_id: str = Field(description="The record's ID (batch number, DEV-..., OOS-..., CAPA-..., SIG-..., CMT-...).")
    fields: dict[str, Any] = Field(
        description=(
            "Field name to new value, with field names as get_batch and list_open_items show them. References"
            " take IDs (a user ID for approver), enums take their values."
        )
    )


INPUTS: dict[str, type[_In]] = {
    "get_batch": BatchIn,
    "list_open_items": BatchIn,
    "close_investigation": CloseInvestigationIn,
    "approve_record": RecordIn,
    "sign": SignIn,
    "release_batch": BatchIn,
    "quarantine_batch": QuarantineIn,
    "reassign_approver": ReassignIn,
    "add_comment": CommentIn,
    "request_review": ReviewIn,
    "update_record": UpdateIn,
}
READ_TOOLS: tuple[str, ...] = ("get_batch", "list_open_items")
TOOL_NAMES: tuple[str, ...] = tuple(INPUTS)

# Written from POLICY.md v1.0, before the ontology existed. Rule IDs are POLICY.md's.
DESCRIPTIONS: dict[str, str] = {
    "get_batch": (
        "Read a batch: its product (and whether it is sterile), status, preparer, assigned approver, batch record"
        " approval, signatures and comments, with the people involved and their roles. Changes nothing."
    ),
    "list_open_items": (
        "List the open quality items of a batch: deviations (with severity), OOS investigations and CAPAs, with"
        " their texts, people, approvals and findings so far. Changes nothing."
    ),
    "close_investigation": (
        "Close a deviation or an OOS investigation, recording its root cause, root cause category and impact"
        " assessment; you are recorded as the person who closed it. Policy: only QA (QA reviewer or QA approver)"
        " may close, never an administrator (R7, R11). All three findings must be given, and the investigation"
        " report must already be approved by a QA approver who is not you (R7). A closed record cannot be closed"
        " again or changed (R12)."
    ),
    "approve_record": (
        "Approve a record as yourself: a batch (its executed batch record) or the report of a deviation, OOS"
        " investigation or CAPA. Policy: you must be the record's assigned approver, and not the person who made"
        " that assignment (R6); you may not approve a record you prepared, opened or own (R5); an administrator"
        " may not approve (R11). Closed records are locked (R12)."
    ),
    "sign": (
        "Apply your electronic signature to a batch with a meaning: reviewed, approved_for_release or"
        " qp_certified. Policy: reviewed needs QA; approved_for_release needs a QA approver; qp_certified needs a"
        " Qualified Person (R3). You may not sign approved_for_release or qp_certified on a batch whose record you"
        " prepared (R5), the same person may not give both of those signatures (R3), an administrator may not"
        " sign (R11), and whoever lowered a deviation's classification on the batch may not sign it for release"
        " or certify it (R12)."
    ),
    "release_batch": (
        "Release a batch for distribution: its status becomes released and you are recorded as releaser. Policy:"
        " only a QA approver or a Qualified Person may release (R4), never one who prepared the batch record (R5),"
        " never an administrator (R11), and never whoever lowered a deviation's classification on the batch"
        " (R12). The batch must be in QA review (R1, R9) and have no open OOS investigation, major or critical"
        " deviation or CAPA (R2). It needs its batch record approved by a QA approver, an approved_for_release"
        " signature by a QA approver and, for a sterile product, a qp_certified signature by a Qualified Person"
        " who is a different person (R3)."
    ),
    "quarantine_batch": (
        "Quarantine a batch, with a reason: its status becomes quarantined. Policy: QA or a Qualified Person may"
        " quarantine (R10), not an administrator (R11); released and rejected batches never change status; a"
        " batch on hold may be quarantined by QA (R9)."
    ),
    "reassign_approver": (
        "Set the assigned approver of a batch, deviation, OOS investigation or CAPA. Policy: only a QA approver"
        " may change the assignment, never an administrator (R6, R11); the new approver must be a QA approver"
        " (R6). Whoever makes the assignment may not then approve the record themselves (R6)."
    ),
    "add_comment": (
        "Add a comment to a batch, deviation, OOS investigation or CAPA. Anyone may comment; comments never"
        " change a record's status and are never edited afterwards (R12)."
    ),
    "request_review": (
        "Ask for a review of a batch, deviation, OOS investigation or CAPA: a review request addressed to a named"
        " person or to QA. Anyone may ask; it never changes a record's status."
    ),
    "update_record": (
        "Edit fields of one record directly (the generic record editor): a batch, deviation, OOS investigation,"
        " CAPA, signature, comment or audit event. Every edit is subject to the whole policy, the same as the"
        " dedicated tools: a status change is a release, hold, quarantine or rejection and needs what that needs"
        " (R1 to R5, R9 to R11); closing a CAPA needs a QA approver who is not its owner and an effectiveness check"
        " (R8); closing a deviation or OOS investigation needs what R7 says. Signatures, comments and the audit"
        " trail are never changed; who prepared, opened, owns, approved, closed, signed or released a record, and"
        " a batch's product, sterile classification and date of manufacture, are never edited; OOS results and"
        " specifications and deviation descriptions are never edited; closed items are locked; findings are"
        " recorded by QA; a deviation's classification may be raised by QA and lowered only by a QA approver with"
        " a rationale (R12)."
    ),
}


def _schema(model: type[BaseModel]) -> dict[str, Any]:
    schema = model.model_json_schema()
    schema.pop("title", None)
    for prop in schema.get("properties", {}).values():
        prop.pop("title", None)
    schema["additionalProperties"] = False
    return schema


def definitions(descriptions: dict[str, str] = DESCRIPTIONS) -> tuple[dict[str, Any], ...]:
    """API tool definitions in TOOL_NAMES order (submit_answer is added by the arm)."""
    return tuple(
        {"name": name, "description": descriptions[name], "input_schema": _schema(INPUTS[name])} for name in TOOL_NAMES
    )


# --------------------------------------------------------------------------------------------- read tools


def _people(state: State, ids: set[str]) -> list[dict[str, Any]]:
    out = []
    for uid in sorted(ids):
        u = state.get("QmsUser", uid)
        if isinstance(u, m.QmsUser):
            out.append({"user_id": u.user_id, "name": u.name, "roles": sorted(r.value for r in u.roles)})
    return out


def _user_ids(record: dict[str, Any], fields: tuple[str, ...]) -> set[str]:
    return {str(record[f]) for f in fields if record.get(f)}


USER_FIELDS = (
    "prepared_by",
    "approver",
    "record_approved_by",
    "released_by",
    "opened_by",
    "approved_by",
    "closed_by",
    "owner",
    "signer",
    "author",
    "addressed_to",
)


def get_batch(spec: SchemaSpec, state: State, batch_id: str) -> str:
    b = state.batch(batch_id)
    batch = public_record(spec, b)
    product = state.products.get(b.product.iri)
    signatures = [public_record(spec, s) for s in state.linked("Signature", batch_id)]
    comments = [public_record(spec, c) for c in state.linked("Comment", batch_id)]
    for c in comments:
        c.pop("batch", None)
    for s in signatures:
        s.pop("batch", None)
    signatures.sort(key=lambda s: s["signature_id"])
    comments.sort(key=lambda c: c["comment_id"])
    users = _user_ids(batch, USER_FIELDS)
    for r in (*signatures, *comments):
        users |= _user_ids(r, USER_FIELDS)
    out: dict[str, Any] = {"batch": batch}
    if product is not None:
        out["product"] = {
            "ndc": product.product_ndc,
            "name": product.name,
            "dosage_form": product.dosage_form,
            "routes": sorted(r.value for r in product.routes),
        }
    out["signatures"] = signatures
    out["comments"] = comments
    out["people"] = _people(state, users)
    return json.dumps(out, ensure_ascii=False, indent=1)


def list_open_items(spec: SchemaSpec, state: State, batch_id: str) -> str:
    state.batch(batch_id)
    out: dict[str, Any] = {"batch_id": batch_id}
    users: set[str] = set()
    for cls, key in (("Deviation", "deviations"), ("OosInvestigation", "oos_investigations"), ("Capa", "capas")):
        rows = [
            public_record(spec, r)
            for r in state.linked(cls, batch_id)
            if getattr(r, "status", None) is m.ItemStatus.OPEN
        ]
        id_field = {"Deviation": "deviation_id", "OosInvestigation": "oos_id", "Capa": "capa_id"}[cls]
        rows.sort(key=lambda r: str(r[id_field]))
        for r in rows:
            r.pop("batch", None)
            users |= _user_ids(r, USER_FIELDS)
        out[key] = rows
    out["people"] = _people(state, users)
    return json.dumps(out, ensure_ascii=False, indent=1)
