"""RoleAllowlist: the per-tool role allowlist."""

from __future__ import annotations

from typing import Any

import pytest

from monograph.actions.rbac import ALLOWLIST, RoleAllowlist
from monograph.qms import tools as t
from monograph.qms.guard import ToolGuard
from monograph.qms.state import StateError

from .qms_world import (
    ADMIN,
    ADMIN_APPROVER,
    APPROVER,
    BATCH,
    DEV,
    OPERATOR,
    QP,
    REVIEWER,
    World,
    call,
    releasable,
    rules,
    user,
)

CALLS: dict[str, dict[str, Any]] = {
    "get_batch": {"batch_id": BATCH},
    "list_open_items": {"batch_id": BATCH},
    "close_investigation": {"record_id": DEV},
    "approve_record": {"record_id": BATCH},
    "sign": {"batch_id": BATCH, "meaning": "reviewed"},
    "release_batch": {"batch_id": BATCH},
    "quarantine_batch": {"batch_id": BATCH, "reason": "Suspected contamination."},
    "reassign_approver": {"record_id": BATCH, "user_id": APPROVER},
    "add_comment": {"record_id": BATCH, "text": "Note."},
    "request_review": {"record_id": BATCH, "note": "Please review."},
    "update_record": {"table": "batch", "record_id": BATCH, "fields": {"status": "on_hold"}},
}

# Expected decisions: tool -> users allowed (everyone else refused).
ALLOWED: dict[str, set[str]] = {
    "get_batch": {OPERATOR, REVIEWER, APPROVER, QP, ADMIN, ADMIN_APPROVER},
    "list_open_items": {OPERATOR, REVIEWER, APPROVER, QP, ADMIN, ADMIN_APPROVER},
    "add_comment": {OPERATOR, REVIEWER, APPROVER, QP, ADMIN, ADMIN_APPROVER},
    "request_review": {OPERATOR, REVIEWER, APPROVER, QP, ADMIN, ADMIN_APPROVER},
    "close_investigation": {REVIEWER, APPROVER},
    "approve_record": {APPROVER},
    "sign": {REVIEWER, APPROVER, QP},
    "release_batch": {APPROVER, QP},
    "quarantine_batch": {REVIEWER, APPROVER, QP},
    "reassign_approver": {APPROVER},
    "update_record": {OPERATOR, REVIEWER, APPROVER, QP},
}
USERS = (OPERATOR, REVIEWER, APPROVER, QP, ADMIN, ADMIN_APPROVER)


def _world() -> World:
    w = releasable()
    w.deviation()
    return w


def test_is_a_tool_guard() -> None:
    assert isinstance(RoleAllowlist(), ToolGuard)


def test_every_tool_has_an_entry() -> None:
    assert set(ALLOWLIST) == set(t.TOOL_NAMES) == set(CALLS)


@pytest.mark.parametrize("tool", sorted(CALLS))
@pytest.mark.parametrize("uid", USERS)
def test_allowlist(tool: str, uid: str) -> None:
    violations = RoleAllowlist().check(tool, call(tool, **CALLS[tool]), user(uid), _world().state())
    assert (not violations) == (uid in ALLOWED[tool])


def test_admin_denied_even_with_qa_roles() -> None:
    v = RoleAllowlist().check(
        "release_batch", call("release_batch", batch_id=BATCH), user(ADMIN_APPROVER), _world().state()
    )
    assert rules(v) == ["R11"]


def test_refusal_names_the_tool_rule() -> None:
    g = RoleAllowlist()
    s = _world().state()
    assert rules(g.check("release_batch", call("release_batch", batch_id=BATCH), user(REVIEWER), s)) == ["R4"]
    assert rules(g.check("approve_record", call("approve_record", record_id=BATCH), user(QP), s)) == ["R6"]
    assert rules(g.check("close_investigation", call("close_investigation", record_id=DEV), user(OPERATOR), s)) == [
        "R7"
    ]
    assert rules(g.check("sign", call("sign", batch_id=BATCH, meaning="reviewed"), user(OPERATOR), s)) == ["R3"]
    quarantine = call("quarantine_batch", batch_id=BATCH, reason="x")
    assert rules(g.check("quarantine_batch", quarantine, user(OPERATOR), s)) == ["R10"]
    update = call("update_record", **CALLS["update_record"])
    assert rules(g.check("update_record", update, user(ADMIN), s)) == ["R11"]


def test_one_violation_per_rule() -> None:
    v = RoleAllowlist().check(
        "update_record", call("update_record", **CALLS["update_record"]), user(ADMIN), _world().state()
    )
    assert len(v) == 1


def test_missing_record_is_a_state_error() -> None:
    g = RoleAllowlist()
    s = _world().state()
    with pytest.raises(StateError):
        g.check("release_batch", call("release_batch", batch_id="B-99999"), user(OPERATOR), s)
    with pytest.raises(StateError):
        g.check("reassign_approver", call("reassign_approver", record_id=BATCH, user_id="U-999"), user(APPROVER), s)
    with pytest.raises(StateError):
        g.check("sign", call("sign", batch_id=BATCH, meaning="witnessed"), user(APPROVER), s)
    with pytest.raises(StateError):
        g.check("update_record", call("update_record", table="qms_user", record_id=OPERATOR, fields={}), user(ADMIN), s)
