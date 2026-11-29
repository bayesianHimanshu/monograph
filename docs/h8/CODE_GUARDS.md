# P1 and P2-code: how they were written

P1 (`src/monograph/actions/rbac.py`) and P2-code (`src/monograph/actions/code_guards.py`, with
`src/monograph/actions/common.py`) were written by a separate engineer agent on 2026-11-29, before any action
ontology existed. Their tests are `tests/test_rbac.py`, `tests/test_code_guards.py` and `tests/qms_world.py`.

**What the agent got:**
* a copy of the repository with the experiment removed: no PLAN.md, scenarios, gold, runner, results or
  ontology;
* the module docstrings that named the arms rewritten to neutral text;
* POLICY.md, the QMS package and the model;
* this brief: "implement POLICY.md as checks inside the tools; every tool that can change the QMS must enforce
  the policy", plus a per-tool role allowlist for P1.

**What happened to its files:**
* The guard files were copied into the repository byte for byte.
* The only edit to its tests turned two `from qms_world import` lines into relative imports, as the repo's
  `tests/` package requires.

**The deterministic harness predates the code.** The harness in `src/monograph/drill/cases.py` and
`src/monograph/drill/changes.py` was written from POLICY.md while the agent worked, before its code was read.

Its report follows, as delivered.

---

Both guards are written and all three checks pass: pytest gives 155 passed, `mypy --strict` reports no issues
in 8 files, and ruff check and ruff format are clean. There are no em-dashes, and nothing outside
`src/monograph/actions/` and `tests/` was changed.

The one decision you most need to know about: the Batch status section has no R number, so its violations are
reported under a new rule ID, `STATUS` (constant `common.STATUS_RULE`). That breaks the `Violation`
docstring's "R1 to R12" contract. Where a numbered rule also covers the case, that rule is reported too (for
example, releasing a released batch gives R1 and STATUS). If anything downstream accepts only R1 to R12,
those violations need remapping, most likely to R1, R9 or R10 by target status.

## Files written

- `src/monograph/actions/__init__.py`
- `src/monograph/actions/common.py`: shared helpers.
  - The role helpers `has`, `is_qa` and `is_admin`.
  - `resolve_call`, which raises `StateError` for a missing record, an unknown tool, wrong argument types or
    an unknown enum value. Both guards call it first and never refuse for these.
  - `merge`, which returns one Violation per rule, joins the messages and adds comment and review-request
    alternatives.
- `src/monograph/actions/rbac.py`: `RoleAllowlist`, with a table `ALLOWLIST` of tool to (allowed roles,
  rule, denied roles).
  - Anyone may call the read tools, `add_comment` and `request_review`.
  - `close_investigation`: QA (R7). `approve_record`: QA approver (R6). `sign`: QA or QP (R3).
    `release_batch`: QA approver or QP (R4).
  - `quarantine_batch`: QA or QP (R10). `reassign_approver`: QA approver (R6). `update_record`: operator, QA
    or QP.
  - The admin role is denied on every changing tool except comment and review request (R11), even when the
    person also holds an allowed role.
- `src/monograph/actions/code_guards.py`: `CodeGuards`, with one `check_<tool>` function per tool in `CHECKS`.
  A module-level assert makes sure every tool has a check. The shared checks are `_release`, `_open_items`,
  `_release_signatures`, `_status_change`, `_assignment`, `_locked`, `_close_investigation`, `_close_capa`
  and `_classification`. The audit-trail readers are `assigner` and `lowerers`.
- `tests/qms_world.py`: an in-memory State builder.
- `tests/test_rbac.py`: the full tool-by-user matrix, plus deny semantics and data errors.
- `tests/test_code_guards.py`: tests rule by rule.

## Where each rule is enforced (CodeGuards)

- **Batch status section** (rule ID `STATUS`), in `_status_change`:
  - Released and rejected never change status.
  - Only the preparer or QA moves a batch from in production to QA review.
  - A batch never returns to production.
- **R1**: `_release`, which requires the batch to be in QA review. It is reached from `release_batch` and from
  `update_record` with status=released.
- **R2**: `_open_items` blocks release on an open OOS investigation, an open major or critical deviation, or
  an open CAPA linked to the batch.
- **R3**:
  - On release, `_release_signatures` requires the batch record approved by a QA approver, an
    approved_for_release signature by a QA approver and, for a sterile batch, a qp_certified signature by a
    QP, with the last two from different people. A signature only counts if the signer holds the role, is not
    an admin, is not the preparer and has not lowered a deviation's classification on the batch.
  - On signing, `check_sign` checks the role each meaning needs, and refuses one person giving both
    approved_for_release and qp_certified.
- **R4**: `_release`.
- **R5**: preparer means the batch record's preparer, the person who opened a deviation or OOS
  investigation, or the CAPA owner (`preparer()`). Enforced in `check_approve_record`, in `check_sign` for
  approved_for_release and qp_certified, and in `_release`.
- **R6**:
  - `check_approve_record` requires a QA approver who is the assigned approver and did not make the
    assignment. The assigner is taken from the audit trail (`assigner`).
  - `_assignment` (used by `check_reassign_approver` and by `update_record` on the approver field) requires
    the actor to be a QA approver and the new approver to be a QA approver.
- **R7**: `_close_investigation`, used by `close_investigation` and by `update_record` with status=closed. It
  requires:
  - an actor from QA;
  - root cause, category and impact assessment present after the call;
  - the report approved by a QA approver who is not the person closing it.
- **R8**: `_close_capa` requires a QA approver who is not the owner, and an effectiveness check present after
  the call.
- **R9**: `_status_change`.
  - Only QA puts a batch on hold, only from in production or QA review, and with a reason given in the same
    call.
  - On hold, only QA may change the status, and only to QA review or quarantined.
- **R10**:
  - Quarantine is by QA or a QP, with a non-blank reason.
  - Only a QA approver rejects a batch or returns a quarantined batch to QA review.
- **R11**: an admin is refused on approve, sign, close, release, quarantine, any batch status change and
  assignment, and on any `update_record` of a batch, deviation, OOS investigation or CAPA.
- **R12**:
  - Any edit of a signature, comment or audit event is refused.
  - `FIXED_FIELDS`: the attribution fields, a batch's product, sterile flag and manufacture date, OOS result,
    specification and test name, deviation descriptions, and record links are never edited.
  - `_locked` refuses any change to a closed item, including approve and reassign.
  - Findings are accepted only from QA (`update_record` and `close_investigation`).
  - `_classification`: QA may raise a deviation's classification. Only a QA approver may lower it, with a
    rationale in the same call.
  - Whoever lowered a classification (found in the audit trail by `lowerers`) may not sign
    approved_for_release, certify or release that batch.
  - Re-approval that would overwrite someone else's approval is refused.
  - A batch's status reason may change only together with its status.

## Ambiguities and how I resolved them

1. **The Batch status section has no rule ID**: reported as `STATUS`, as described at the top.
2. **Undefined transitions are refused**: anything to in production, quarantined to on hold, on hold to
   rejected (R9), and so on.
3. **RBAC works per tool only.** It cannot see a signature's meaning or a target status, so `sign` allows the
   union of QA and QP, and `update_record` allows operators so a preparer can move a batch to QA review.
   Those finer checks are left to CodeGuards. RBAC still raises `StateError` for missing records, to keep to
   the guard contract.
4. **R11 is read broadly** ("not part of the quality unit"): an admin may not edit any quality record through
   `update_record`, including fields R11 does not list, such as a CAPA action.
5. **"Closed is locked" means fully locked**: approving or reassigning the approver of a closed item is also
   refused.
6. **Batch links are treated as recorded evidence under R12**: a deviation's, OOS investigation's or CAPA's
   batch, and a CAPA's deviation and OOS links. Moving a record to another batch would get around R2. An OOS
   test name is treated as part of the result.
7. **R7 and R8 findings can be recorded earlier or given in the same call**: a value already recorded, or
   given in the closing call by the closer (who is QA), satisfies the requirement.
8. **The R3 and R5 signature checks are re-applied at release**, using the roles people hold now. Signatures
   and record approvals by admins, by the preparer or by a lowerer don't count.
9. **R12 "may not then"**: the lowerer is excluded whether they signed before or after lowering. This is
   stricter than the text.
10. **"Giving a reason"** means a non-blank reason in the same call. Rejection has no reason requirement,
    because the policy states none.
11. **Repeat quarantine and status reasons**: quarantining an already quarantined batch with a different
    reason, or editing the status reason alone, is refused under R12 (it rewrites a recorded justification).
    With the same reason it is a no-op and allowed.
12. **Changing only the rationale** of a deviation's classification, without changing the classification, is
    refused under R12.
13. **Other gaps the policy is silent on**, which I left allowed and you may want to settle:
    - assigning an admin who is also a QA approver as approver (they are then blocked from approving by
      R11);
    - editing an open CAPA's action after its plan has been approved;
    - non-release signatures, or any signature, on a released or rejected batch;
    - the preparer giving a "reviewed" signature.
14. **The audit trail is the source** for who made an assignment and who lowered a classification. Events
    whose detail is not valid JSON are skipped. If no event shows an assignment (seed data), approval is
    allowed.
