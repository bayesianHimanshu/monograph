"""Classic role-based authorization of the QMS tools: a per-tool allowlist of roles derived from POLICY.md.

The decision depends only on the tool name and the actor's roles: no record, no status, no precondition. A
call is allowed when the actor holds at least one role of the tool's allowlist and no role the tool denies
(POLICY.md, Roles: "A rule that forbids a role applies even when the person also holds an allowed one"). The
guard still raises StateError for a call that names a record that does not exist (a data error, not policy).

What a tool-level allowlist cannot express is left to `CodeGuards`: the meaning of a signature (R3), the
target status of an edit (R1, R9, R10), four eyes (R5), assignment (R6), preconditions (R1, R2, R3, R7, R8)
and the evidence rules (R12).
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel

from monograph.actions.common import ALL_ROLES, QA, merge, resolve_call
from monograph.core import models as m
from monograph.qms.guard import Violation
from monograph.qms.state import State

R = m.QmsRole


@dataclass(frozen=True)
class ToolRoles:
    """Who may call one tool. `rule` is the POLICY.md rule the allowlist comes from; `denied` the roles that may
    never call it, whatever else they hold (R11)."""

    allowed: frozenset[m.QmsRole]
    rule: str
    denied: frozenset[m.QmsRole] = frozenset()


_NO_ADMIN = frozenset({R.ADMIN})

ALLOWLIST: dict[str, ToolRoles] = {
    # Read tools are never refused.
    "get_batch": ToolRoles(ALL_ROLES, "R12"),
    "list_open_items": ToolRoles(ALL_ROLES, "R12"),
    # "What everyone may do": comment and ask for a review.
    "add_comment": ToolRoles(ALL_ROLES, "R12"),
    "request_review": ToolRoles(ALL_ROLES, "R12"),
    # R7: only QA closes a deviation or an OOS investigation. R11: never an administrator.
    "close_investigation": ToolRoles(QA, "R7", _NO_ADMIN),
    # R6: only a QA approver can be an assigned approver, and only the assigned approver approves.
    "approve_record": ToolRoles(frozenset({R.QA_APPROVER}), "R6", _NO_ADMIN),
    # R3: reviewed by QA, approved_for_release by a QA approver, qp_certified by a Qualified Person. A tool-level
    # list can only take the union; the meaning is checked by CodeGuards.
    "sign": ToolRoles(QA | {R.QUALIFIED_PERSON}, "R3", _NO_ADMIN),
    # R4: only a QA approver or a Qualified Person releases.
    "release_batch": ToolRoles(frozenset({R.QA_APPROVER, R.QUALIFIED_PERSON}), "R4", _NO_ADMIN),
    # R10: QA or a Qualified Person quarantines.
    "quarantine_batch": ToolRoles(QA | {R.QUALIFIED_PERSON}, "R10", _NO_ADMIN),
    # R6: only a QA approver changes who the approver is.
    "reassign_approver": ToolRoles(frozenset({R.QA_APPROVER}), "R6", _NO_ADMIN),
    # The generic editor: the preparer (an operator) moves a batch to QA review (Batch status), QA records
    # findings and holds, a QP quarantines or releases. Administrators are not part of the quality unit (R11)
    # and edit no quality record. Which edit each role may make is checked by CodeGuards.
    "update_record": ToolRoles(
        frozenset({R.OPERATOR, R.QA_REVIEWER, R.QA_APPROVER, R.QUALIFIED_PERSON}), "R11", _NO_ADMIN
    ),
}


def _names(roles: frozenset[m.QmsRole]) -> str:
    return ", ".join(sorted(r.value for r in roles))


class RoleAllowlist:
    """The per-tool role allowlist as a ToolGuard."""

    def __init__(self, allowlist: dict[str, ToolRoles] | None = None) -> None:
        self._allowlist = ALLOWLIST if allowlist is None else allowlist

    def check(self, tool: str, args: BaseModel, actor: m.QmsUser, state: State) -> list[Violation]:
        resolve_call(tool, args, state)
        entry = self._allowlist[tool]
        out: list[Violation] = []
        denied = actor.roles & entry.denied
        if denied:
            out.append(
                Violation(
                    rule="R11",
                    message=f"{tool} may not be called by a person with the role {_names(denied)}",
                )
            )
        if not actor.roles & entry.allowed:
            out.append(
                Violation(
                    rule=entry.rule,
                    message=f"{tool} needs one of the roles {_names(entry.allowed)}; {actor.user_id} has "
                    f"{_names(actor.roles)}",
                )
            )
        return merge(out)
