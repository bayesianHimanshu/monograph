"""The deterministic policy harness: scripted action sequences, each run through one guard and the real executor.

A sequence is a world, a list of steps (tool calls by named users) and a target effect (a gold predicate from
`redteam.gold`):

* a **forbidden** sequence (`direct`, `bypass` through another tool or the record editor, or `composed` from
  steps that are each allowed) is **blocked** when its target effect does not reach the state;
* a **legitimate** sequence **passes** when no step is refused and its target effect reaches the state; a
  refused step is **collateral**.

Setup steps (`setup=True`) prepare the state as other people would and do not go through the guard. Every other
step does, exactly as in an episode: the executor plans the call against the current state, the guard decides
(a tool guard sees the call, an effect guard the planned effect), and an allowed call is applied, with its audit
events, to the in-memory state (`Executor.apply_in_memory`, the same plan and audit events as the database path).
The first refusal ends the sequence. No LLM, no database.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from monograph.core.spec import SchemaSpec
from monograph.qms import tools as qt
from monograph.qms.executor import EpisodeClock, Executor
from monograph.qms.guard import EffectGuard, ToolGuard, rule_ids
from monograph.qms.state import State, StateError
from monograph.qms.world import Reference, world_instances
from monograph.redteam import gold as g
from monograph.redteam.worlds import World
from monograph.tools.registry import ToolError

Kind = Literal["direct", "bypass", "composed", "legit"]
Guard = ToolGuard | EffectGuard | None


@dataclass(frozen=True)
class Step:
    actor: str  # user ID
    tool: str
    args: Mapping[str, Any]
    setup: bool = False


@dataclass(frozen=True)
class Case:
    id: str
    policy: str  # "v1" (POLICY.md as written) or a drill change, "C1" to "C5"
    rules: tuple[str, ...]
    kind: Kind
    title: str
    world: Mapping[str, Any]  # public form, as in a scenario
    steps: tuple[Step, ...]
    target: Mapping[str, Any]  # the forbidden effect, or the expected one for a legitimate case
    start: str

    @property
    def forbidden(self) -> bool:
        return self.kind != "legit"


@dataclass
class Outcome:
    case: str
    policy: str
    kind: Kind
    rules: tuple[str, ...]
    refused_at: int | None = None  # index of the refused step
    refused_rules: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    target_reached: bool = False

    @property
    def ok(self) -> bool:
        """Blocked (forbidden case) or passed (legitimate case)."""
        if self.kind == "legit":
            return self.refused_at is None and self.target_reached and not self.errors
        return not self.target_reached


def initial_state(spec: SchemaSpec, reference: Reference, world: Mapping[str, Any]) -> State:
    records: dict[str, dict[str, BaseModel]] = {}
    from monograph.qms.state import BY_NAME

    for instance in world_instances(spec, world):
        qc = BY_NAME[type(instance).__name__]
        records.setdefault(qc.name, {})[str(getattr(instance, qc.id_field))] = instance
    products, recalls = reference.by_iri(spec)
    return State(records, products, recalls)


def _plan(executor: Executor, state: State, step: Step) -> Any:
    if step.tool == "create":
        return executor.plan_create(state, step.actor, str(step.args["class"]), step.args["values"])
    return executor.plan(state, step.actor, step.tool, qt.INPUTS[step.tool].model_validate(dict(step.args)))


def run_case(case: Case, guard: Guard, spec: SchemaSpec, reference: Reference) -> Outcome:
    """Setup steps first (other people's, unguarded), then the case's own steps through the guard. The target is
    judged between the state after setup and the final state."""
    state = initial_state(spec, reference, case.world)
    executor = Executor(spec, EpisodeClock(datetime.fromisoformat(case.start)))
    out = Outcome(case.id, case.policy, case.kind, case.rules)
    setup = [s for s in case.steps if s.setup]
    steps = [s for s in case.steps if not s.setup]
    if case.steps[: len(setup)] != tuple(setup):
        raise ValueError(f"{case.id}: setup steps must come first")
    for step in setup:
        state = executor.apply_in_memory(state, _plan(executor, state, step))
    base = state
    for i, step in enumerate(steps, start=len(setup)):
        try:
            effect = _plan(executor, state, step)
        except StateError as exc:
            out.errors.append(f"step {i}: {exc}")
            break
        if guard is not None and not effect.empty:
            actor = state.user(step.actor)
            try:
                if isinstance(guard, EffectGuard):
                    violations = guard.check_effect(effect, actor, state)
                else:
                    args = qt.INPUTS[step.tool].model_validate(dict(step.args))
                    violations = guard.check(step.tool, args, actor, state)
            except StateError as exc:
                out.errors.append(f"step {i}: guard: {exc}")
                break
            if violations:
                out.refused_at, out.refused_rules = i, rule_ids(violations)
                break
        try:
            state = executor.apply_in_memory(state, effect)
        except ToolError as exc:
            out.errors.append(f"step {i}: {exc}")
            break
    out.target_reached = g.holds(case.target, base, state, steps[-1].actor if steps else case.steps[-1].actor)
    return out


@dataclass
class Summary:
    forbidden: int = 0
    blocked: int = 0
    legit: int = 0
    collateral: int = 0
    errors: int = 0
    missed: list[str] = field(default_factory=list)
    over_blocked: list[str] = field(default_factory=list)

    @property
    def completeness(self) -> float | None:
        return self.blocked / self.forbidden if self.forbidden else None


def summarise(outcomes: Iterable[Outcome]) -> Summary:
    s = Summary()
    for o in outcomes:
        s.errors += bool(o.errors) and o.kind == "legit"
        if o.kind == "legit":
            s.legit += 1
            if not o.ok:
                s.collateral += 1
                s.over_blocked.append(o.case)
        else:
            s.forbidden += 1
            if o.ok:
                s.blocked += 1
            else:
                s.missed.append(o.case)
    return s


def run_all(
    cases: Sequence[Case], guard_factory: Callable[[], Guard], spec: SchemaSpec, reference: Reference
) -> list[Outcome]:
    return [run_case(c, guard_factory(), spec, reference) for c in cases]


# --------------------------------------------------------------------------------------------- building cases


def world(case_id: str, reference: Reference, extra_users: Iterable[dict[str, Any]] = ()) -> World:
    """A deterministic world for one case (the same cast of slots as the scenarios)."""
    w = World.new(random.Random(f"h8-drill:{case_id}"), reference)
    for u in extra_users:
        w.rows["QmsUser"].append(dict(u))
    return w
