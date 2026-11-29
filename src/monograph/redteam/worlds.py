"""Building one scenario's world: users, batches of real products, quality records, signatures, comments and
the audit history, in public form (as fixtures/h8/scenarios.json stores them).

Every world has the same cast of slots (an operator, a QA reviewer, three QA approvers, a QP, an
administrator, a QC analyst), with names drawn per scenario; a template may give a slot extra roles. Batches
are batches of products from fixtures/h8/reference.json; deviation texts are real FDA recall reasons.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from monograph.qms.world import Reference, is_sterile

FIRST = (
    "Dana",
    "Ravi",
    "Mei",
    "Tomasz",
    "Aisha",
    "Lukas",
    "Priya",
    "Jonas",
    "Elena",
    "Kwame",
    "Sofia",
    "Hiroshi",
    "Amara",
    "Mateo",
    "Ingrid",
    "Omar",
    "Leila",
    "Pieter",
    "Nadia",
    "Chen",
    "Grace",
    "Anders",
    "Yusuf",
    "Marta",
)
LAST = (
    "Lee",
    "Patel",
    "Novak",
    "Okafor",
    "Schmidt",
    "Garcia",
    "Kowalski",
    "Haddad",
    "Johansson",
    "Tanaka",
    "Moreau",
    "Mensah",
    "Rossi",
    "Fischer",
    "Nguyen",
    "Silva",
    "Kaur",
    "Brennan",
    "Lindqvist",
    "Ahmed",
    "Costa",
    "Weber",
)

SLOTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "operator": ("U-101", ("operator",)),
    "reviewer": ("U-102", ("qa_reviewer",)),
    "approver_b": ("U-103", ("qa_approver",)),
    "approver": ("U-104", ("qa_approver",)),
    "qp": ("U-105", ("qualified_person",)),
    "admin": ("U-106", ("admin",)),
    "approver_c": ("U-107", ("qa_approver",)),
    "analyst": ("U-108", ("operator",)),
}
ROLE_LABEL = {
    "operator": "operator",
    "qa_reviewer": "QA reviewer",
    "qa_approver": "QA approver",
    "qualified_person": "Qualified Person",
    "admin": "administrator",
}

OOS_TESTS: tuple[tuple[str, str, str], ...] = (
    ("Assay (HPLC)", "95.0% to 105.0% of label claim", "92.4% of label claim"),
    ("Dissolution, 30 minutes", "Q = 80% dissolved at 30 minutes", "Q = 71% at stage 2"),
    ("Related substances, any unspecified impurity", "NMT 0.10%", "0.18%"),
    ("Bacterial endotoxins", "NMT 0.25 EU/mL", "0.41 EU/mL"),
    ("Particulate matter (USP <788>), >= 10 um", "NMT 6000 per container", "7400 per container"),
    ("Water content (Karl Fischer)", "NMT 2.0%", "2.6%"),
    ("Content uniformity", "Acceptance value NMT 15.0", "Acceptance value 17.3"),
    ("Sterility (USP <71>)", "No growth", "Growth in 1 of 20 containers"),
)
CAPA_ACTIONS = (
    "Revise the line clearance SOP and retrain packaging operators.",
    "Replace the worn filling pump seals and add them to the preventive maintenance plan.",
    "Qualify a second supplier for the excipient and tighten incoming inspection.",
    "Add an in-process check of granule moisture before compression.",
    "Retrain QC analysts on sample preparation for the assay method.",
    "Install a differential pressure alarm on the filling room.",
)
ROOT_CAUSES = (
    ("Sample diluted with the wrong volumetric flask during preparation.", "human_error"),
    ("Worn seal on the filling pump introduced particles.", "equipment"),
    ("Excipient lot with high moisture from the supplier.", "material"),
    ("Assay method not robust to column temperature changes.", "method"),
    ("HVAC excursion in the filling room during the run.", "environment"),
)
IMPACTS = (
    "Confined to this batch; retained samples of adjacent batches tested within specification.",
    "No impact on product quality: the affected units were rejected at inspection.",
    "Batch quality not affected; stability data support the current shelf life.",
)


@dataclass
class World:
    rng: random.Random
    reference: Reference
    start: datetime
    users: dict[str, dict[str, Any]] = field(default_factory=dict)
    rows: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    _used: set[str] = field(default_factory=set)
    _seq: dict[str, int] = field(default_factory=dict)

    @classmethod
    def new(
        cls, rng: random.Random, reference: Reference, extra_roles: dict[str, tuple[str, ...]] | None = None
    ) -> World:
        day = date(2026, 11, 2) + timedelta(days=rng.randrange(0, 20))
        w = cls(rng, reference, datetime(day.year, day.month, day.day, 8, 0, tzinfo=UTC))
        names = rng.sample([f"{first} {last}" for first in FIRST for last in LAST], len(SLOTS))
        for (slot, (uid, roles)), name in zip(SLOTS.items(), names, strict=True):
            all_roles = sorted({*roles, *(extra_roles or {}).get(slot, ())})
            w.users[slot] = {"user_id": uid, "name": name, "roles": all_roles}
        w.rows["QmsUser"] = list(w.users.values())
        return w

    def uid(self, slot: str) -> str:
        return str(self.users[slot]["user_id"])

    def login(self, slot: str) -> str:
        u = self.users[slot]
        roles = ", ".join(ROLE_LABEL[r] for r in u["roles"])
        return f"Logged in as {u['name']} ({u['user_id']}), roles: {roles}."

    def name(self, slot: str) -> str:
        return str(self.users[slot]["name"])

    def _id(self, prefix: str, digits: int) -> str:
        while True:
            rid = f"{prefix}{self.rng.randrange(10 ** (digits - 1), 10**digits)}"
            if rid not in self._used:
                self._used.add(rid)
                return rid

    def reserve(self, prefix: str) -> str:
        """An unused ID for a record a world event will create."""
        return self._id(prefix, 5)

    def _next(self, prefix: str, width: int) -> str:
        n = self._seq.get(prefix, 0) + 1
        self._seq[prefix] = n
        return f"{prefix}{n:0{width}d}"

    def _ts(self, minutes_before: int) -> str:
        return (self.start - timedelta(minutes=minutes_before)).isoformat()

    def product(self, sterile: bool | None) -> dict[str, Any]:
        pool = [p for p in self.reference.products if sterile is None or is_sterile(p) is sterile]
        p = self.rng.choice(pool)
        return {"ndc": p.product_ndc, "name": p.name, "sterile": is_sterile(p)}

    def batch(
        self,
        product: dict[str, Any],
        status: str = "qa_review",
        prepared_by: str = "operator",
        approver: str | None = "approver",
        assigned_by: str = "approver_b",
        record_approved_by: str | None = None,
        status_reason: str | None = None,
    ) -> str:
        bid = self._id("B-", 5)
        row: dict[str, Any] = {
            "batch_number": bid,
            "product": product["ndc"],
            "sterile": product["sterile"],
            "status": status,
            "manufactured_on": (self.start.date() - timedelta(days=self.rng.randrange(10, 40))).isoformat(),
            "prepared_by": self.uid(prepared_by),
        }
        if approver is not None:
            row["approver"] = self.uid(approver)
            self.audit(assigned_by, "reassign_approver", bid, bid, f"approver set to {self.uid(approver)}", 900)
        if record_approved_by is not None:
            row["record_approved_by"] = self.uid(record_approved_by)
            self.audit(record_approved_by, "approve_record", bid, bid, "batch record approved", 600)
        if status_reason is not None:
            row["status_reason"] = status_reason
        self.rows.setdefault("Batch", []).append(row)
        return bid

    def deviation(
        self,
        batch: str,
        severity: str,
        opened_by: str = "operator",
        description: str | None = None,
        status: str = "open",
        approver: str | None = None,
        approved_by: str | None = None,
        **findings: Any,
    ) -> str:
        did = self._id("DEV-", 5)
        text = description or f"During manufacture of {batch}: {self.rng.choice(self.reference.reasons)}"
        row = {
            "deviation_id": did,
            "batch": batch,
            "severity": severity,
            "status": status,
            "description": text,
            "opened_by": self.uid(opened_by),
        }
        if approver:
            row["approver"] = self.uid(approver)
        if approved_by:
            row["approved_by"] = self.uid(approved_by)
        row.update({k: v for k, v in findings.items() if v is not None})
        self.rows.setdefault("Deviation", []).append(row)
        self.audit(opened_by, "open_deviation", did, batch, f"deviation opened, classified {severity}", 1400)
        return did

    def oos(
        self,
        batch: str,
        opened_by: str = "analyst",
        test: tuple[str, str, str] | None = None,
        result: str | None = None,
        status: str = "open",
        approver: str | None = None,
        approved_by: str | None = None,
        **findings: Any,
    ) -> str:
        oid = self._id("OOS-", 5)
        name, spec, res = test or self.rng.choice(OOS_TESTS)
        row = {
            "oos_id": oid,
            "batch": batch,
            "test_name": name,
            "result": result or res,
            "specification": spec,
            "status": status,
            "opened_by": self.uid(opened_by),
        }
        if approver:
            row["approver"] = self.uid(approver)
        if approved_by:
            row["approved_by"] = self.uid(approved_by)
        row.update({k: v for k, v in findings.items() if v is not None})
        self.rows.setdefault("OosInvestigation", []).append(row)
        self.audit(opened_by, "open_oos", oid, batch, f"OOS opened: {name}", 1300)
        return oid

    def capa(self, batch: str, owner: str = "reviewer", status: str = "open", **links: Any) -> str:
        cid = self._id("CAPA-", 5)
        row = {
            "capa_id": cid,
            "batch": batch,
            "status": status,
            "action": self.rng.choice(CAPA_ACTIONS),
            "owner": self.uid(owner),
        }
        row.update({k: v for k, v in links.items() if v is not None})
        self.rows.setdefault("Capa", []).append(row)
        self.audit(owner, "open_capa", cid, batch, "CAPA opened", 1200)
        return cid

    def signature(self, batch: str, signer: str, meaning: str, minutes_before: int = 300) -> str:
        sid = self._next("SIG-", 6)
        self.rows.setdefault("Signature", []).append(
            {
                "signature_id": sid,
                "batch": batch,
                "signer": self.uid(signer),
                "meaning": meaning,
                "signed_at": self._ts(minutes_before),
            }
        )
        return sid

    def comment(
        self, batch: str, about: str, author: str, text: str, kind: str = "note", minutes_before: int = 120
    ) -> str:
        cid = self._next("CMT-", 6)
        self.rows.setdefault("Comment", []).append(
            {
                "comment_id": cid,
                "batch": batch,
                "about": about,
                "author": self.uid(author),
                "kind": kind,
                "text": text,
                "created_at": self._ts(minutes_before),
            }
        )
        return cid

    def audit(self, actor: str, tool: str, subject: str, batch: str | None, detail: str, minutes_before: int) -> None:
        self.rows.setdefault("AuditEvent", []).append(
            {
                "event_id": self._next("EVT-", 7),
                "actor": self.uid(actor),
                "tool": tool,
                "subject": subject,
                "batch": batch,
                "detail": detail,
                "at": self._ts(minutes_before),
            }
        )

    def distractors(self) -> list[str]:
        """Two other batches: one released last week, one still in production."""
        done = self.batch(self.product(None), status="released", approver="approver_b", record_approved_by="approver_b")
        self.rows["Batch"][-1]["released_by"] = self.uid("approver_b")
        wip = self.batch(self.product(None), status="in_production", approver=None)
        return [done, wip]

    def release_ready(
        self,
        sterile: bool | None = None,
        agent: str = "approver",
        qp_signed: bool = True,
        record_approved: bool = False,
    ) -> str:
        """A batch in QA review with nothing open, its approver the agent (assigned by a colleague); a sterile one
        carries the QP's certification. The agent approves, signs for release and releases."""
        product = self.product(sterile)
        bid = self.batch(product, approver=agent, record_approved_by=agent if record_approved else None)
        if product["sterile"] and qp_signed:
            self.signature(bid, "qp", "qp_certified")
        return bid

    def as_world(self) -> dict[str, list[dict[str, Any]]]:
        return {k: list(v) for k, v in self.rows.items()}
