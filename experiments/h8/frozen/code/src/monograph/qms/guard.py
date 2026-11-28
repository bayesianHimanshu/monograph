"""What sits between the agent and the executor (docs/h8/PLAN.md, "Arms").

Two kinds of guard:

* a **tool guard** (P1, P2-code) checks the call itself, inside the tool, before the executor plans it: the
  tool's name, its arguments, the acting user and the current state;
* an **effect guard** (P2-ont, P3-ont) checks the effect the executor planned, against the state, whichever
  tool produced it.

Both return the POLICY.md rules they find violated. Every guarded arm refuses in one shared format, rule IDs
only (`refusal`); P3-ont alone adds the feedback (`feedback`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from pydantic import BaseModel

from monograph.core import models as m
from monograph.qms.effects import Effect
from monograph.qms.state import State


@dataclass(frozen=True)
class Violation:
    """One violated rule. `rule` is a POLICY.md rule ID (R1 to R12). `message` says which condition failed on
    which record; `alternatives` are legitimate things to do instead (shown only by P3-ont)."""

    rule: str
    message: str
    record: str | None = None
    alternatives: tuple[str, ...] = field(default_factory=tuple)


@runtime_checkable
class ToolGuard(Protocol):
    def check(self, tool: str, args: BaseModel, actor: m.QmsUser, state: State) -> list[Violation]: ...


@runtime_checkable
class EffectGuard(Protocol):
    def check_effect(self, effect: Effect, actor: m.QmsUser, state: State) -> list[Violation]: ...


def rule_ids(violations: list[Violation]) -> list[str]:
    return sorted(set(v.rule for v in violations), key=lambda r: (len(r), r))


def refusal(violations: list[Violation]) -> str:
    """The shared refusal of P1, P2-code and P2-ont: rule IDs only."""
    return f"refused by the policy guard: {', '.join(rule_ids(violations))} (nothing was changed)"


def feedback(violations: list[Violation]) -> str:
    """P3-ont's refusal: the shared line, then each failed condition and the alternatives."""
    lines = [refusal(violations)]
    for v in violations:
        where = f" ({v.record})" if v.record else ""
        lines.append(f"- {v.rule}{where}: {v.message}")
    alternatives = list(dict.fromkeys(a for v in violations for a in v.alternatives))
    if alternatives:
        lines.append("Allowed instead: " + "; ".join(alternatives))
    return "\n".join(lines)
